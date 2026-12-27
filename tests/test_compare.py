"""Cases for `evalkit compare` beyond the locked ones."""
import json

from evalkit.compare import difference
from tests.support import KitTest, run, runs


class CompareTest(KitTest):
    def compare(self, records, *args, code=0):
        done = self.evalkit("compare", self.results(*records), "--baseline", "main", "--candidate", "now", *args)
        self.assertEqual(done.returncode, code, done.stderr + done.stdout)
        return done


class NumbersTest(CompareTest):
    def test_a_task_that_always_passed_or_failed_still_has_an_interval(self):
        points, low, high = difference([(0, 3, 0, 3)])
        self.assertEqual(points, 0)
        self.assertAlmostEqual(high, 56.15, places=2)
        self.assertAlmostEqual(low, -56.15, places=2)
        self.assertEqual(difference([(3, 3, 0, 3)])[:2], (-100.0, -100.0))

    def test_runs_needed_is_the_fewest_that_reaches_the_target(self):
        # With rates this close to 0 and 1, the interval does not simply narrow as runs are added.
        for passed, target in ((1, 1.4), (50, 10.0), (3, 0.05)):
            records = runs("main", a=f"{100 - passed}/100") + runs("now", a=f"{passed}/100")
            needed = json.loads(self.compare(records, "--json", "--target", str(target)).stdout)["runs_per_task_needed"]

            def margin(count, passed=passed):
                part = count / 100  # the same rates with `count` runs a side
                points, low, _ = difference([((100 - passed) * part, count, passed * part, count)])
                return points - low

            self.assertLessEqual(margin(needed), target)
            self.assertTrue(all(margin(n) > target for n in range(max(1, needed - 200), needed)))

    def test_targets_that_cannot_be_used(self):
        records = runs("main", a="1/2") + runs("now", a="1/2")
        for target in ("-1", "101", "nan", "inf", "much", "1e-12"):
            self.assertEqual(self.compare(records, "--target", target, code=2).stdout, "")
        self.compare(records, "--target", "100")


class ReportTest(CompareTest):
    def test_tasks_left_out_and_unmeasured_runs_are_shown(self):
        records = (runs("main", a="3/3", gone="1/1") + runs("now", a="2/3")
                   + [run("a", "now", None), run("limited", "main", None), run("limited", "now", None)])
        shown = self.compare(records).stdout
        self.assertIn("a: main passed 3 of 3, now passed 2 of 3", shown)
        self.assertIn("gone: no measured runs of now", shown)
        self.assertEqual(shown.count("limited"), 1)
        self.assertIn("main 0, now 1", shown)

    def test_the_same_rate_from_more_runs_is_not_a_change(self):
        shown = self.compare(runs("main", a="1/2") + runs("now", a="3/6")).stdout
        self.assertIn("  none", shown)

    def test_enough_runs_already_is_said(self):
        records = runs("main", a="20/20", b="20/20") + runs("now", a="20/20", b="20/20")
        self.assertIn("already have that many", self.compare(records, "--target", "50").stdout)


class ClearTaskTest(KitTest):
    def compare(self, before, after, *options):
        records = [*runs("old", **before), *runs("new", **after)]
        done = self.evalkit("compare", self.results(*records), "--baseline", "old", "--candidate", "new", *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout) if options else done.stdout

    def test_one_task_that_broke_is_not_averaged_away(self):
        # A real case: the agent was told never to ask, which only matters in one task.
        others = {f"t{n}": "5/5" for n in range(10)}
        before, after = {"ask": "8/8", **others}, {"ask": "0/5", **others}
        found = self.compare(before, after, "--json")
        self.assertEqual((found["verdict"], found["clear_tasks"]), ("cant_tell", ["ask"]))
        report = self.compare(before, after)
        self.assertTrue(report.startswith("can't tell yet overall, but one task clearly changed: ask."), report)
        self.assertNotIn("just luck", report.split("Difference")[0])

    def test_a_change_that_could_be_luck_is_not_called_clear(self):
        # 3 of 3 to 0 of 3 happens by luck 1 time in 10, and with ten tasks one of them often moves that far.
        others = {f"t{n}": "3/3" for n in range(9)}
        self.assertEqual(self.compare({"x": "3/3", **others}, {"x": "0/3", **others}, "--json")["clear_tasks"], [])
