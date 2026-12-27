"""Pass or fail a pull request, based on the output of `evalkit compare --json` (see docs/FORMAT.md)."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .results import BadInput

VERDICTS = ("better", "worse", "cant_tell")
SIDES = ("baseline", "candidate")
MIN_RUNS = 3  # with fewer runs than this, one task is too little to block on


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("comparison", metavar="COMPARISON",
                        help="a file holding what `evalkit compare --json` printed, or - for standard input")
    parser.add_argument("--allow-missing", action="store_true",
                        help="only warn about tasks the candidate has no runs of")


def run(args: argparse.Namespace) -> int:
    reasons, warnings, summary = _judge(_read(args.comparison), args.allow_missing)
    lines = [f"## evalkit gate: {'blocked' if reasons else 'may merge'}", "", summary]
    if reasons:
        lines += ["", "### Why", "", *(f"- {reason}" for reason in reasons)]
    if warnings:
        lines += ["", *(f"- Warning: {warning}" for warning in warnings)]
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    page = os.environ.get("GITHUB_STEP_SUMMARY")
    if page:
        try:
            with open(page, "a", encoding="utf-8") as file:
                file.write(text)
        except OSError as err:
            raise BadInput(f"cannot add the summary to GITHUB_STEP_SUMMARY: {err}") from err
    return 1 if reasons else 0


def _read(source: str) -> Any:
    try:
        raw = sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes()
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_repeats)
    except (OSError, ValueError, RecursionError) as err:
        raise BadInput(f"cannot read the comparison from {source}: {err}. "
                       "Pass what `evalkit compare --json` printed") from err


def _no_repeats(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    """JSON keeps the last of two equal keys, which would silently drop the other."""
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("a field appears twice in one object")
    return data


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise BadInput(f"the comparison can't be used: {what}. Make it again with `evalkit compare --json`")


def _field(data: Any, name: str, kind: type) -> Any:
    # `type` rather than `isinstance`, so that true is not taken for 1.
    _need(isinstance(data, dict) and type(data.get(name)) is kind, f"{name!r} is missing or is not a {kind.__name__}")
    return data[name]


def _count(data: Any, name: str, least: int = 0) -> int:
    value = _field(data, name, int)
    _need(value >= least, f"{name!r} is below {least}")
    return value


def _name(data: Any, key: str) -> str:
    value = _field(data, key, str)
    _need(value != "", f"{key!r} is empty")
    return value


def _points(data: Any, name: str) -> float:
    value = data.get(name) if isinstance(data, dict) else None
    # The range also rules out NaN and infinity.
    _need(type(value) in (int, float) and -100 <= value <= 100, f"difference {name!r} is not from -100 to 100")
    return value


def _judge(data: Any, allow_missing: bool) -> Tuple[List[str], List[str], str]:
    """Check every field that is used, then return the reasons to block, the warnings and a summary line."""
    _need(_count(data, "schema") == 1, "only schema 1 is understood")
    verdict = _field(data, "verdict", str)
    _need(verdict in VERDICTS, f"unknown verdict {verdict!r}")

    difference = _field(data, "difference", dict)
    points, low, high = (_points(difference, name) for name in ("points", "low", "high"))
    _need(low <= points <= high, "the difference is not inside its interval")
    # The numbers are rounded and the verdict isn't, so 0.0 fits any verdict. 'worse' blocks whatever they say.
    _need(not (verdict == "better" and low < 0 or verdict == "cant_tell" and (low > 0 or high < 0)),
          f"verdict {verdict!r} does not fit the interval from {low} to {high}")

    reasons: List[str] = []
    warnings: List[str] = []
    seen = set()

    def new_task(entry: Any) -> str:
        task = _name(entry, "task")
        _need(task not in seen, f"task {task!r} is listed twice")
        seen.add(task)
        return task

    change = f"{points:+.1f} points (95% interval {low:+.1f} to {high:+.1f})"
    if verdict == "worse":
        reasons.append(f"The candidate is worse: {change}.")

    tasks = _field(data, "tasks", list)
    _need(bool(tasks), "no task was compared")
    failed = dict.fromkeys(SIDES, 0)
    for entry in tasks:
        task = new_task(entry)
        counts = {}
        for side in SIDES:
            result = _field(entry, side, dict)
            passed, total = _count(result, "passed"), _count(result, "runs", 1)
            _need(passed <= total, f"task {task!r} passed more runs than it had")
            counts[side] = passed, total
            failed[side] += total - passed
        (before, before_total), (after, after_total) = counts["baseline"], counts["candidate"]
        if before == before_total >= MIN_RUNS and after_total >= MIN_RUNS and after * 2 < after_total:
            reasons.append(f"Task {_escape(task)} passed all {before_total} baseline runs, "
                           f"but only {after} of {after_total} candidate runs.")

    for entry in _field(data, "not_compared", list):
        task = new_task(entry)
        missing = _field(entry, "missing", str)
        _need(missing in SIDES, f"task {task!r} is missing from neither baseline nor candidate")
        if missing == "baseline":
            warnings.append(f"Task {_escape(task)} is new, so there is nothing to compare it with.")
        elif allow_missing:
            warnings.append(f"Task {_escape(task)} has no candidate runs. This is allowed.")
        else:
            reasons.append(f"Task {_escape(task)} has no candidate runs.")

    names, wrong = {}, {}
    for side in SIDES:
        totals = _field(data, side, dict)
        names[side] = _escape(_name(totals, "name"))
        wrong[side] = _count(totals, "wrongly_passed")
        _need(wrong[side] <= failed[side], f"the {side} has more wrongly passed runs than failed runs")
    if wrong["candidate"] > wrong["baseline"]:
        warnings.append(f"More runs wrongly passed: {wrong['candidate']} for the candidate, "
                        f"{wrong['baseline']} for the baseline.")

    if verdict == "cant_tell":
        needed = _count(data, "runs_per_task_needed", 1)
        warnings.append(f"We can't tell yet whether the candidate is better or worse. "
                        f"Runs of each task needed, for each version: {needed}.")

    summary = f"{names['candidate']} compared with {names['baseline']}: {verdict.replace('_', ' ')}, {change}."
    return reasons, warnings, summary


def _escape(name: str) -> str:
    """A name as plain text in Markdown and HTML, on one line."""
    text = "".join(c if c == "-" or c == " " or c.isalnum() or (not c.isascii() and c.isprintable())
                   else f"&#{ord(c)};" if c.isprintable() else " " for c in name)
    # A name must not put the word "blocked" into a summary that lets the pull request merge.
    return re.sub("(?i)(block)(e)(d)", lambda m: f"{m[1]}&#{ord(m[2])};{m[3]}", text)
