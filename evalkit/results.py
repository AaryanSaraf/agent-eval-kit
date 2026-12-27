"""Read saved eval runs. The file format is described in docs/FORMAT.md."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional

# What each verdict means for `success`. None: the run says nothing about the agent, such as a usage limit.
VERDICTS = {"right": True, "wrongly_passed": False, "not_solved": False, "not_measured": None}


class BadInput(Exception):
    """The input can't be used. The message says what to change."""


class Run(NamedTuple):
    task: str
    version: str
    commit: str
    batch: str
    repeat: int
    verdict: str
    success: Optional[bool]
    attempts: int
    cost_usd: float
    seconds: float
    reason: str
    recording: Optional[Path]  # the folder with this run's recording, which may not exist. None: not saved


def load(paths: Iterable[Path]) -> List[Run]:
    """Every run in some results.jsonl files, in order."""
    runs = []
    for path in paths:
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as err:
            raise BadInput(f"cannot read {path}: {err}") from err
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                runs.append(_run(json.loads(line), Path(path).parent))
            except (ValueError, KeyError, TypeError) as err:
                raise BadInput(f"{path}, line {number} is not a saved run: {err!r}") from err
    return runs


def _run(data: Dict[str, Any], folder: Path) -> Run:
    if data["verdict"] not in VERDICTS or data["success"] is not VERDICTS[data["verdict"]]:
        raise ValueError(f"verdict {data['verdict']!r} with success {data['success']!r}")
    recording = data.get("recording")
    for name in ("task", "version", "commit", "batch"):
        if not isinstance(data[name], str):
            raise TypeError(f"{name} must be text")
    if not isinstance(recording, (str, type(None))):
        raise TypeError("recording must be text")
    return Run(data["task"], data["version"], data["commit"], data["batch"], int(data["repeat"]), data["verdict"],
               data["success"], int(data["attempts"]), float(data["cost_usd"]), float(data["seconds"]),
               data.get("reason", ""), folder / recording if recording else None)


def select(runs: List[Run], name: str) -> List[Run]:
    """The runs of one version: `VERSION`, or `VERSION@BATCH` or `VERSION@COMMIT` to be exact.

    Refuses to mix commits, because the result would describe a version that never existed.
    """
    chosen = [r for r in runs if r.version == name]
    if not chosen and "@" in name:
        version, where = name.rsplit("@", 1)
        chosen = [r for r in runs if r.version == version and where in (r.batch, r.commit)]
    if not chosen:
        known = ", ".join(sorted({r.version for r in runs})) or "none"
        raise BadInput(f"no runs of {name!r}. Versions in these results: {known}")
    commits = sorted({r.commit for r in chosen})
    if len(commits) > 1:
        raise BadInput(f"{name!r} covers {len(commits)} different commits: {', '.join(commits)}. "
                       f"Pick one, such as {chosen[-1].version}@{chosen[-1].commit}")
    return chosen
