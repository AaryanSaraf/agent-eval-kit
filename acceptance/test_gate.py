"""What `evalkit gate` and the GitHub Action have to do. The one who builds them can't change this file."""
import copy
import json
import os
import re
import shutil
import subprocess

from tests.support import REPO, KitTest


def side(name, **fields):
    return {"name": name, "commit": f"{name}-commit", "runs": 10, "not_measured": 0, "success_rate": 100.0,
            "always_passed": 2, "wrongly_passed": 0, "cost_usd": 0.07, "seconds": 14.0, **fields}


def task(name, before, after):
    (a, m), (b, n) = (map(int, text.split("/")) for text in (before, after))
    return {"task": name, "baseline": {"passed": a, "runs": m}, "candidate": {"passed": b, "runs": n}}


FINE = {
    "schema": 1, "baseline": side("main"), "candidate": side("now"),
    "tasks": [task("easy", "5/5", "5/5"), task("hard", "2/5", "3/5")], "not_compared": [],
    "difference": {"points": 10.0, "low": 1.0, "high": 19.0}, "verdict": "better",
    "target_points": 10.0, "runs_per_task_needed": 40,
}


def but(**fields):
    return {**copy.deepcopy(FINE), **fields}


class GateTest(KitTest):
    def gate(self, comparison, *args, **env):
        path = self.base / "comparison.json"
        path.write_text(comparison if isinstance(comparison, str) else json.dumps(comparison))
        return self.evalkit("gate", str(path), *args, **{"GITHUB_STEP_SUMMARY": "", **env})

    def assert_blocked(self, done, *words):
        self.assertEqual(done.returncode, 1, done.stderr + done.stdout)
        for word in ("blocked", *words):
            self.assertIn(word.lower(), done.stdout.lower())

    def assert_passed(self, done, *words):
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertNotIn("blocked", done.stdout.lower())
        for word in words:
            self.assertIn(word.lower(), done.stdout.lower())


class DecisionTest(GateTest):
    def test_better_passes(self):
        self.assert_passed(self.gate(FINE), "better")

    def test_worse_is_blocked_with_the_size(self):
        self.assert_blocked(self.gate(but(verdict="worse", difference={"points": -25.0, "low": -43.8, "high": -0.7})),
                            "-25.0", "-43.8", "-0.7")

    def test_cannot_tell_passes_with_a_warning(self):
        unsure = but(verdict="cant_tell", difference={"points": -5.0, "low": -20.0, "high": 10.0})
        self.assert_passed(self.gate(unsure), "warning", "can't tell yet", "40")

    def test_a_task_that_always_passed_and_now_mostly_fails_is_blocked_whatever_the_average(self):
        for after in ("0/5", "2/5", "1/3"):
            broken = but(tasks=[task("easy", "5/5", after), task("hard", "0/5", "5/5")])
            self.assert_blocked(self.gate(broken), "easy")

    def test_one_that_was_shaky_or_barely_ran_is_not(self):
        for before, after in (("4/5", "0/5"), ("5/5", "3/5"), ("2/2", "0/5"), ("5/5", "0/2"), ("4/4", "2/4")):
            self.assert_passed(self.gate(but(tasks=[task("easy", before, after)])))

    def test_a_task_the_new_version_did_not_run_is_blocked_unless_allowed(self):
        gone = but(not_compared=[{"task": "gone", "missing": "candidate"}])
        self.assert_blocked(self.gate(gone), "gone")
        self.assert_passed(self.gate(gone, "--allow-missing"), "warning", "gone")
        self.assert_passed(self.gate(but(not_compared=[{"task": "brand-new", "missing": "baseline"}])), "brand-new")

    def test_more_false_claims_of_success_are_a_warning(self):
        self.assert_passed(self.gate(but(candidate=side("now", wrongly_passed=2))), "warning", "wrongly passed")

    def test_every_reason_is_listed(self):
        done = self.gate(but(verdict="worse", tasks=[task("one", "5/5", "0/5"), task("two", "5/5", "0/5")],
                             not_compared=[{"task": "gone", "missing": "candidate"}]))
        self.assert_blocked(done, "one", "two", "gone", "worse")


class UnusableInputTest(GateTest):
    def test_what_it_cannot_read_never_passes(self):
        without = {k: v for k, v in FINE.items() if k != "tasks"}
        for bad in ("", "not json", "[]", "{}", without, but(schema=2), but(verdict="great"), but(tasks=[]),
                    but(tasks=[{"task": "easy"}]), but(tasks="easy"), but(difference={}), but(not_compared=None),
                    but(tasks=[task("easy", "5/5", "9/5")])):
            done = self.gate(bad)
            self.assertEqual(done.returncode, 2, (bad, done.stdout, done.stderr))
            self.assertTrue(done.stderr.startswith("evalkit: "), done.stderr)
        self.assertEqual(self.evalkit("gate", str(self.base / "missing.json")).returncode, 2)

    def test_reads_standard_input(self):
        self.assertEqual(self.evalkit("gate", "-", stdin=json.dumps(FINE)).returncode, 0)
        self.assertEqual(self.evalkit("gate", "-").returncode, 2)


class ActionTest(GateTest):
    def test_the_summary_is_added_to_the_page_github_shows(self):
        page = self.base / "summary.md"
        page.write_text("before\n")
        done = self.gate(but(verdict="worse"), GITHUB_STEP_SUMMARY=str(page))
        self.assertEqual(page.read_text(), "before\n" + done.stdout)

    def test_names_from_a_pull_request_cannot_add_markup(self):
        odd = "x|<img src=y>\n# Passed"
        shown = self.gate(but(tasks=[task(odd, "5/5", "0/5")])).stdout
        self.assertNotIn("<img", shown)
        self.assertNotIn("\n# Passed", shown)

    def act(self, comparison, code=0, **env):
        """Run action.sh as GitHub would, with a stand-in for `evalkit compare`."""
        copy_of = self.base / "action"
        shutil.copytree(REPO, copy_of, ignore=shutil.ignore_patterns(".git", ".harness", "__pycache__"))
        (copy_of / "evalkit" / "compare.py").write_text(
            "import json, os, sys\n"
            "def add_arguments(parser):\n"
            "    parser.add_argument('results', nargs='+')\n"
            "    for name in ('--baseline', '--candidate', '--target'):\n"
            "        parser.add_argument(name)\n"
            "    parser.add_argument('--json', action='store_true')\n"
            "def run(args):\n"
            "    open(os.environ['SEEN'], 'w').write(json.dumps(vars(args), default=str))\n"
            f"    print({json.dumps(comparison)!r})\n"
            f"    return {code}\n")
        work = self.base / "checkout"
        work.mkdir()
        self.seen = self.base / "seen.json"
        given = {"RESULTS": "evals/results.jsonl", "BASELINE": "main", "CANDIDATE": "now", **env}
        return subprocess.run(["bash", str(copy_of / "action.sh")], cwd=work, capture_output=True, text=True,
                              timeout=60, env={**os.environ, "GITHUB_ACTION_PATH": str(copy_of), "SEEN": str(self.seen),
                                   "GITHUB_STEP_SUMMARY": "", **given})

    def test_the_action_compares_then_decides(self):
        done = self.act(FINE)
        self.assertEqual(done.returncode, 0, done.stderr)
        seen = json.loads(self.seen.read_text())
        self.assertEqual((seen["results"], seen["baseline"], seen["candidate"], seen["json"]),
                         (["evals/results.jsonl"], "main", "now", True))

    def test_the_action_fails_when_the_gate_does(self):
        self.assertEqual(self.act(but(verdict="worse")).returncode, 1)

    def test_the_action_fails_when_there_is_nothing_to_compare(self):
        self.assertNotEqual(self.act(FINE, code=2).returncode, 0)

    def test_inputs_are_never_run_as_code(self):
        name = "main; touch pwned $(touch pwned) `touch pwned`"
        self.act(FINE, BASELINE=name)
        self.assertEqual(json.loads(self.seen.read_text())["baseline"], name)
        self.assertEqual(list(self.base.rglob("pwned")), [])

    def test_action_yml_hands_inputs_over_as_variables_only(self):
        text = (REPO / "action.yml").read_text()
        self.assertRegex(text, r"using:\s*[\"']?composite")
        self.assertIn("action.sh", text)
        for name in ("RESULTS", "BASELINE", "CANDIDATE"):
            self.assertRegex(text, rf"(?m)^\s+{name}: \${{{{ inputs\.{name.lower()} }}}}\s*$")
        for line in text.splitlines():
            if "${{" in line:
                self.assertRegex(line, r"^\s+[A-Z_]+: \$\{\{ inputs\.[a-z-]+ \}\}\s*$")
        self.assertFalse(re.search(r"uses:", text), "nothing from outside is needed")
