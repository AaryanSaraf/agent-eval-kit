"""`evalkit grade`, with a stand-in for the judge. It never calls a real model."""
import json
import sys

from tests.support import KitTest, run

JUDGE = """
import json, sys
asked = sys.stdin.read()
with open({log!r}, "a") as log:
    log.write(json.dumps(asked) + "\\n")
if "CRASH" in asked: sys.exit("no luck")
if "CHATTY" in asked: print("Looks fine to me!"); sys.exit()
if "VAGUE" in asked: print(json.dumps({{"verdict": "fail", "problems": []}})); sys.exit()
bad = "BUG" in asked
problem = {{"requirement": "add two numbers", "where": "shop/sums.py", "what_happens": "it subtracts them"}}
print(json.dumps({{"verdict": "fail" if bad else "pass", "problems": [problem] if bad else []}}))
"""


class GradeTest(KitTest):
    def setUp(self):
        super().setUp()
        project = self.base / "tasks" / "easy" / "project"
        (project / "docs").mkdir(parents=True)
        (project / "docs" / "sums.md").write_text("Sums are whole numbers.\n")
        (project / "logo.png").write_bytes(b"\x89PNG\x00\xff")
        (project.parent / "case.json").write_text(json.dumps(
            {"why": "SECRET reason", "task": {"objective": "Add two numbers.", "acceptance": ["true"]}}))
        (project.parent / "proof").mkdir()
        (project.parent / "proof" / "proof_test.py").write_text("SECRET check\n")
        self.log = self.base / "asked.jsonl"
        (self.base / "judge.py").write_text(JUDGE.format(log=str(self.log)))

    def saved(self, name, change="+good\n", verdict="right", **fields):
        folder = self.base / "recordings" / name
        folder.mkdir(parents=True)
        if change is not None:
            (folder / "change.diff").write_text(change)
        success = {"right": True, "not_measured": None}.get(verdict, False)
        return run(verdict=verdict, success=success, recording=f"recordings/{name}", **fields)

    def grade(self, *records, args=()):
        return self.evalkit("grade", self.results(*records), "--tasks", str(self.base / "tasks"),
                            "--judge", f"{sys.executable} {self.base / 'judge.py'}", *args)

    def test_names_what_went_wrong_and_where(self):
        done = self.grade(self.saved("one"), self.saved("two", "+BUG\n", "wrongly_passed"))
        self.assertEqual(done.returncode, 1, done.stderr)
        for words in ("recordings/two", "add two numbers", "shop/sums.py", "it subtracts them"):
            self.assertIn(words, done.stdout)
        self.assertNotIn("recordings/one", done.stdout)
        self.assertIn("found 1 of the 1", done.stdout)

    def test_nothing_wrong(self):
        done = self.grade(self.saved("one"), self.saved("two"))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_judge_sees_the_work_but_never_the_answer(self):
        self.grade(self.saved("one", "+BUG\n", "wrongly_passed"))
        [asked] = map(json.loads, self.log.read_text().splitlines())
        for words in ("Add two numbers.", "docs/sums.md", "Sums are whole numbers.", "+BUG"):
            self.assertIn(words, asked)
        for words in ("SECRET", "wrongly_passed", "PNG"):
            self.assertNotIn(words, asked)

    def test_an_unusable_answer_is_never_a_pass(self):
        for change in ("+CRASH\n", "+CHATTY\n", "+VAGUE\n"):
            with self.subTest(change):
                done = self.grade(self.saved(change.strip("+\n")), self.saved(change.strip("+\n") + "-2", change))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("no usable answer", done.stdout)
                self.assertIn(f"recordings/{change.strip('+').strip()}-2", done.stdout)

    def test_runs_with_nothing_to_grade_are_counted(self):
        done = self.grade(self.saved("one"), self.saved("two", None, "not_solved"), run(recording=None))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Graded 1 of 3 runs", done.stdout)
        done = self.grade(self.saved("three", None, "not_solved"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("change.diff", done.stderr)

    def test_an_unknown_task_is_an_error(self):
        for name in ("other", "../easy", ""):
            with self.subTest(name):
                done = self.grade(self.saved(f"r{len(name)}", task=name))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("--tasks", done.stderr)

    def test_one_version_only(self):
        done = self.grade(self.saved("one"), self.saved("two", "+BUG\n", version="old"), args=("--version", "now"))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("Graded 1 of 1 run", done.stdout)

    def test_json(self):
        done = self.grade(self.saved("one", "+BUG\n"), self.saved("two", "+CRASH\n", "wrongly_passed"),
                          self.saved("three", "+BUG\n", "wrongly_passed"), args=("--json",))
        self.assertEqual(done.returncode, 1, done.stderr)
        shown = json.loads(done.stdout)
        self.assertEqual(shown["schema"], 1)
        self.assertEqual([r["verdict"] for r in shown["runs"]], ["fail", None, "fail"])
        self.assertEqual(shown["runs"][0]["problems"][0]["where"], "shop/sums.py")
        self.assertEqual(shown["agreement"], {"wrong": 1, "found": 1, "flagged": 2, "confirmed": 1})
