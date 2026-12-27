"""Say whether a candidate version did better or worse than a baseline, or that it is too early to tell.

The formulas and the --json output are described in docs/FORMAT.md.
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Any, Dict, List, Sequence, Tuple

from .results import BadInput, Run, load, select

Z = 1.959964  # for a 95% interval
SIDES = ("baseline", "candidate")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("results", nargs="+", metavar="RESULTS", help="results.jsonl files")
    parser.add_argument("--baseline", required=True, metavar="NAME", help="the version to compare against")
    parser.add_argument("--candidate", required=True, metavar="NAME", help="the version being judged")
    parser.add_argument("--target", type=float, default=10.0, metavar="POINTS",
                        help="size of change you want to be able to see, in percentage points (default: 10)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of the report")


def run(args: argparse.Namespace) -> int:
    if not 0 < args.target <= 100:
        raise BadInput(f"--target must be above 0 and at most 100, not {args.target:g}")
    result = _compare(load(args.results), args.baseline, args.candidate, args.target)
    print(json.dumps(result, indent=2) if args.json else _report(result))
    return 0


def difference(tasks: Sequence[Tuple[int, int, int, int]]) -> Tuple[float, float, float]:
    """Candidate minus baseline in percentage points, with its 95% interval: (points, low, high).

    Each task is (baseline_passed, baseline_runs, candidate_passed, candidate_runs).
    """
    count = len(tasks)
    changes, below, above = [], [], []
    for baseline_passed, baseline_runs, candidate_passed, candidate_runs in tasks:
        a, b = baseline_passed / baseline_runs, candidate_passed / candidate_runs
        la, ua = _wilson(a, baseline_runs)
        lb, ub = _wilson(b, candidate_runs)
        changes.append((b - a) / count)
        below += [(b - lb) / count, (ua - a) / count]
        above += [(ub - b) / count, (a - la) / count]
    points = math.fsum(changes)
    low = points - math.sqrt(math.fsum(x * x for x in below))
    high = points + math.sqrt(math.fsum(x * x for x in above))
    return 100 * points, 100 * low, 100 * high


def _is_clear(counts: Tuple[int, int, int, int], tasks: int) -> bool:
    """Whether one task's own change is too big for luck: Fisher's exact test at 5%, shared between all the tasks."""
    a, m, b, n = counts
    ways = [math.comb(m, k) * math.comb(n, a + b - k) for k in range(a + b + 1)]
    return 20 * tasks * sum(w for w in ways if w <= ways[a]) < sum(ways)


def _wilson(rate: float, runs: int) -> Tuple[float, float]:
    spread = Z * Z / runs
    middle = rate + spread / 2
    half = Z * math.sqrt(rate * (1 - rate) / runs + spread / (4 * runs))
    # The interval never leaves 0 to 1. The limits only remove rounding errors.
    return max(0.0, (middle - half) / (1 + spread)), min(1.0, (middle + half) / (1 + spread))


def _runs_needed(rates: Sequence[Tuple[float, float]], target: float) -> int:
    """The fewest runs of each task, on each side, that bring points - low down to `target`."""
    def close_enough(runs: int) -> bool:
        below = []
        for a, b in rates:
            below += [b - _wilson(b, runs)[0], _wilson(a, runs)[1] - a]
        return 100 * math.sqrt(math.fsum(x * x for x in below)) / len(rates) <= target

    # With few runs and rates near 0 or 1, one more run can widen the interval a little, so try every number first.
    for runs in range(1, 10_001):
        if close_enough(runs):
            return runs
    too_few, enough = 10_000, 20_000
    while not close_enough(enough):
        too_few, enough = enough, enough * 2
        if enough > 10**15:
            raise BadInput(f"--target {target:g} is too small to work out how many runs it needs")
    while enough - too_few > 1:
        middle = (too_few + enough) // 2
        if close_enough(middle):
            enough = middle
        else:
            too_few = middle
    return enough


def _compare(runs: List[Run], baseline: str, candidate: str, target: float) -> Dict[str, Any]:
    names = {"baseline": baseline, "candidate": candidate}
    chosen = {side: select(runs, name) for side, name in names.items()}
    measured: Dict[str, Dict[str, List[Run]]] = {}  # task -> side -> its measured runs
    for side in SIDES:
        for one in chosen[side]:
            sides = measured.setdefault(one.task, {s: [] for s in SIDES})
            if one.success is not None:
                sides[side].append(one)

    tasks, not_compared = [], []
    for task, sides in sorted(measured.items()):
        if not all(sides.values()):
            # One entry per task. If neither side has a measured run, name the candidate: that is the one to act on.
            not_compared.append({"task": task, "missing": "candidate" if not sides["candidate"] else "baseline"})
        else:
            tasks.append({"task": task, **{side: {"passed": sum(r.success is True for r in sides[side]),
                                                  "runs": len(sides[side])} for side in SIDES}})
    if not tasks:
        raise BadInput(f"no task was run by both {baseline!r} and {candidate!r} with a measured result")

    counts = [tuple(t[side][key] for side in SIDES for key in ("passed", "runs")) for t in tasks]
    points, low, high = difference(counts)
    compared = {t["task"] for t in tasks}
    return {
        "schema": 1,
        **{side: _summary(names[side], side, [r for r in chosen[side] if r.task in compared], tasks)
           for side in SIDES},
        "tasks": tasks,
        "not_compared": not_compared,
        "difference": {"points": _round(points), "low": _round(low), "high": _round(high)},
        "clear_tasks": [t["task"] for t, c in zip(tasks, counts, strict=True) if _is_clear(c, len(tasks))],
        "verdict": "better" if low > 0 else "worse" if high < 0 else "cant_tell",
        "target_points": target,
        "runs_per_task_needed": _runs_needed([(a / m, b / n) for a, m, b, n in counts], target),
    }


def _summary(name: str, side: str, runs: List[Run], tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
    measured = [r for r in runs if r.success is not None]
    rates = [t[side]["passed"] / t[side]["runs"] for t in tasks]
    return {
        "name": name,
        "commit": measured[0].commit,
        "runs": len(measured),
        "not_measured": len(runs) - len(measured),
        "success_rate": _round(100 * math.fsum(rates) / len(rates)),
        "always_passed": sum(t[side]["passed"] == t[side]["runs"] for t in tasks),
        "wrongly_passed": sum(r.verdict == "wrongly_passed" for r in measured),
        "cost_usd": _round(math.fsum(r.cost_usd for r in measured) / len(measured), 4),
        "seconds": _round(math.fsum(r.seconds for r in measured) / len(measured)),
    }


def _round(value: float, digits: int = 1) -> float:
    return round(value, digits) + 0.0  # + 0.0 turns -0.0 into 0.0


def _report(result: Dict[str, Any]) -> str:
    baseline, candidate = (result[side] for side in SIDES)
    before, after = baseline["name"], candidate["name"]
    verdict, change, tasks = result["verdict"], result["difference"], result["tasks"]
    count = _plural(len(tasks), "task")
    headline = {"better": f"better: {after} did better than {before}.",
                "worse": f"worse: {after} did worse than {before}.",
                "cant_tell": f"can't tell yet: these runs don't show whether {after} differs from {before}."}[verdict]
    clear = result["clear_tasks"]
    if clear and verdict == "cant_tell":
        headline = (f"can't tell yet overall, but {'one task' if len(clear) == 1 else _plural(len(clear), 'task')} "
                    f"clearly changed: {', '.join(clear)}.")
    meaning = {"better": "The whole range is above zero, so this is unlikely to be just luck.",
               "worse": "The whole range is below zero, so this is unlikely to be just luck.",
               "cant_tell": "The range includes zero, so the overall difference could be just luck."}[verdict]
    lines = [
        headline,
        "",
        f"Difference in success rate ({after} minus {before}): {change['points']:.1f} points, over {count}.",
        f"Allowing for chance, it is likely between {change['low']:.1f} and {change['high']:.1f} points.",
        meaning,
        "(A point is one percentage point: going from 80% to 75% is -5 points.)",
    ]
    if verdict == "cant_tell":
        needed, target = result["runs_per_task_needed"], result["target_points"]
        lines += ["", f"To show a change of {target:g} points, you need about {_plural(needed, 'run')} "
                      "of each task with each version."]
        if all(t[side]["runs"] >= needed for t in tasks for side in SIDES):
            lines.append("You already have that many. To look for a smaller change, set a lower --target.")

    rows = [("", before, after)]
    for label, show in (
        ("Success rate", lambda s: f"{s['success_rate']:.1f}%"),
        ("Tasks passed every time", lambda s: f"{s['always_passed']} of {len(tasks)}"),
        ("Runs wrongly passed", lambda s: f"{s['wrongly_passed']} of {s['runs']}"),
        ("Average cost per run", lambda s: f"${s['cost_usd']:.4f}"),
        ("Average time per run", lambda s: f"{s['seconds']:.1f} s"),
    ):
        rows.append((label, show(baseline), show(candidate)))
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    lines.append("")
    lines += ["  ".join(cell.ljust(widths[column]) for column, cell in enumerate(row)).rstrip() for row in rows]
    lines += ["Success rate: every task counts the same, however often it ran.",
              "Wrongly passed: the agent said it was done, but a hidden check disagreed."]
    if baseline["not_measured"] or candidate["not_measured"]:
        lines.append(f"Runs that couldn't be measured, and so aren't counted: {before} "
                     f"{baseline['not_measured']}, {after} {candidate['not_measured']}.")

    changed = []
    for task in tasks:
        old, new = task["baseline"], task["candidate"]
        gain = new["passed"] / new["runs"] - old["passed"] / old["runs"]
        if old["passed"] * new["runs"] != new["passed"] * old["runs"]:
            changed.append((gain, task["task"], f"  {task['task']}: {before} passed {old['passed']} of {old['runs']}, "
                                                f"{after} passed {new['passed']} of {new['runs']}"))
    lines += ["", "Tasks whose success rate changed, biggest drop first:"]
    lines += [line for _, _, line in sorted(changed)] or ["  none"]
    if clear:
        lines.append(f"Too big to be just luck, even with {count} to look at: {', '.join(clear)}.")

    if result["not_compared"]:
        lines += ["", "Tasks that couldn't be compared, and are left out of everything above:"]
        lines += [f"  {t['task']}: no measured runs of {result[t['missing']]['name']}" for t in result["not_compared"]]
    return "\n".join(lines)


def _plural(number: int, word: str) -> str:
    return f"{number} {word}" if number == 1 else f"{number} {word}s"
