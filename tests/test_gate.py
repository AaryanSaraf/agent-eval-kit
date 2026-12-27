"""Cases for `evalkit gate` that the locked tests in acceptance/ don't cover."""
import json
import os
import subprocess

from tests.support import REPO, KitTest


def comparison(task="easy", after=5, **fields):
    side = {"name": "main", "wrongly_passed": 0}
    return {"schema": 1, "baseline": side, "candidate": {**side, "name": "now"},
            "tasks": [{"task": task, "baseline": {"passed": 5, "runs": 5}, "candidate": {"passed": after, "runs": 5}}],
            "not_compared": [], "difference": {"points": 0.0, "low": -10.0, "high": 10.0}, "verdict": "cant_tell",
            "runs_per_task_needed": 13, **fields}


class GateTest(KitTest):
    def gate(self, given, **env):
        text = given if isinstance(given, str) else json.dumps(given)
        return self.evalkit("gate", "-", stdin=text, **{"GITHUB_STEP_SUMMARY": "", **env})

    def test_damaged_or_contradictory_input_never_passes(self):
        good = json.dumps(comparison())
        entry = comparison()["tasks"][0]
        for bad in (
            good.replace('"schema": 1', '"schema": true'),
            good.replace('"verdict": "cant_tell"', '"verdict": "worse", "verdict": "cant_tell"'),
            good.replace('"low": -10.0', '"low": NaN'),
            good.replace('"runs_per_task_needed": 13', '"runs_per_task_needed": null'),
            "[" * 100000,
            comparison(verdict="better"),
            comparison(difference={"points": 5.0, "low": 1.0, "high": 9.0}),
            comparison(difference={"points": 20.0, "low": -10.0, "high": 10.0}),
            comparison(tasks=[entry, entry]),
            comparison(not_compared=[{"task": "easy", "missing": "candidate"}]),
            comparison(not_compared=[{"task": "other", "missing": "both"}]),
            comparison(candidate={"name": "now", "wrongly_passed": 1}),
            comparison(candidate={"name": "now"}),
        ):
            done = self.gate(bad)
            self.assertEqual(done.returncode, 2, (str(bad)[:300], done.stdout, done.stderr[-300:]))
            self.assertTrue(done.stderr.startswith("evalkit: "), done.stderr[-300:])

    def test_odd_names_are_shown_safely(self):
        new = {"task": "Blocked-push [x](y) @team \ud800\u202e", "missing": "baseline"}
        done = self.gate(comparison(not_compared=[new]))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("blocked", done.stdout.lower())
        self.assertIn("Block&#101;d-push &#91;x&#93;&#40;y&#41; &#64;team", done.stdout)

    def test_a_summary_that_cannot_be_written_does_not_pass(self):
        done = self.gate(comparison(), GITHUB_STEP_SUMMARY=str(self.base))
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_the_action_fails_when_an_input_is_not_set(self):
        env = {k: v for k, v in os.environ.items() if k not in ("RESULTS", "BASELINE", "CANDIDATE")}
        done = subprocess.run(["bash", str(REPO / "action.sh")], env={**env, "GITHUB_ACTION_PATH": str(REPO)},
                              cwd=self.base, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0, done.stderr)
