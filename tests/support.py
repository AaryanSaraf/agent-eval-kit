"""Shared test setup: a throwaway folder, made-up runs and the real command."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO = Path(__file__).resolve().parent.parent
VERDICTS = {True: "right", False: "not_solved", None: "not_measured"}


def run(task: str = "easy", version: str = "now", success: Optional[bool] = True, **fields: Any) -> Dict[str, Any]:
    """One saved run, as `harness eval --save` writes it."""
    return {"at": "2026-12-28T02:40:00+0530", "event": "run", "batch": "b1", "task": task, "version": version,
            "commit": f"{version}-commit", "repeat": 1, "verdict": VERDICTS[success], "success": success, "attempts": 1,
            "cost_usd": 0.05, "seconds": 20.0, "reason": "", "recording": f"recordings/b1/{task}-1", **fields}


def runs(version: str, **passed: str) -> List[Dict[str, Any]]:
    """runs("now", easy="4/5") is five runs of `easy`, four of them right."""
    out = []
    for task, text in passed.items():
        good, total = map(int, text.split("/"))
        out += [run(task, version, i < good, repeat=i + 1) for i in range(total)]
    return out


class KitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="evalkit-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)

    def results(self, *records: Dict[str, Any], name: str = "results.jsonl") -> str:
        path = self.base / name
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return str(path)

    def evalkit(self, *args: str, stdin: str = "", **env: str) -> "subprocess.CompletedProcess[str]":
        return subprocess.run([sys.executable, "-m", "evalkit", *args], cwd=REPO, input=stdin, capture_output=True,
                              text=True, timeout=60, env={**os.environ, **env})
