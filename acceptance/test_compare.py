"""What `evalkit compare` has to do. The one who builds it can't change this file."""
import json
import random
from pathlib import Path

from tests.support import KitTest, run, runs


class CompareTest(KitTest):
    def compare(self, records, *args, code=0):
        done = self.evalkit("compare", self.results(*records), "--baseline", "main", "--candidate", "now", *args)
        self.assertEqual(done.returncode, code, done.stderr + done.stdout)
        return done

    def data(self, records, *args):
        return json.loads(self.compare(records, "--json", *args).stdout)

    def assert_difference(self, data, points, low, high):
        for name, value in (("points", points), ("low", low), ("high", high)):
            self.assertAlmostEqual(data["difference"][name], value, delta=0.11, msg=name)


class NumbersTest(CompareTest):
    def test_a_task_that_broke_makes_it_worse(self):
        same = {"a": "5/5", "b": "5/5", "c": "5/5"}
        data = self.data(runs("main", **same, d="5/5") + runs("now", **same, d="0/5"))
        self.assert_difference(data, -25.0, -43.8, -0.7)
        self.assertEqual((data["schema"], data["verdict"], data["runs_per_task_needed"]), (1, "worse", 13))
        self.assertEqual((data["baseline"]["success_rate"], data["candidate"]["success_rate"]), (100.0, 75.0))
        self.assertEqual((data["baseline"]["always_passed"], data["candidate"]["always_passed"]), (4, 3))
        self.assertEqual(data["tasks"][3], {"task": "d", "baseline": {"passed": 5, "runs": 5},
                                            "candidate": {"passed": 0, "runs": 5}})

    def test_the_same_the_other_way_round_is_better(self):
        same = {"a": "5/5", "b": "5/5", "c": "5/5"}
        data = self.data(runs("main", **same, d="0/5") + runs("now", **same, d="5/5"))
        self.assert_difference(data, 25.0, 0.7, 43.8)
        self.assertEqual(data["verdict"], "better")

    def test_all_passing_is_not_certainty(self):
        same = {"a": "5/5", "b": "5/5", "c": "5/5", "d": "5/5"}
        data = self.data(runs("main", **same) + runs("now", **same))
        self.assert_difference(data, 0.0, -21.7, 21.7)
        self.assertEqual((data["verdict"], data["runs_per_task_needed"]), ("cant_tell", 16))

    def test_a_big_gain_can_still_be_luck(self):
        data = self.data(runs("main", a="4/5", b="3/5", c="5/5", d="2/5")
                         + runs("now", a="5/5", b="4/5", c="5/5", d="4/5"))
        self.assert_difference(data, 20.0, -4.8, 40.0)
        self.assertEqual((data["verdict"], data["runs_per_task_needed"]), ("cant_tell", 29))

    def test_every_task_weighs_the_same_however_often_it_ran(self):
        data = self.data(runs("main", a="9/10", b="4/4") + runs("now", a="3/5", b="2/8"))
        self.assert_difference(data, -52.5, -73.4, -16.2)
        self.assertEqual((data["candidate"]["success_rate"], data["runs_per_task_needed"]), (42.5, 39))

    def test_the_target_changes_how_many_runs_are_needed(self):
        same = {"a": "5/5", "b": "5/5", "c": "5/5", "d": "5/5"}
        records = runs("main", **same) + runs("now", **same)
        data = self.data(records, "--target", "20")
        self.assertEqual(data["target_points"], 20.0)
        self.assertLess(data["runs_per_task_needed"], 7)
        self.compare(records, "--target", "0", code=2)

    def test_false_alarms_are_rare_and_big_drops_are_seen(self):
        from evalkit.compare import difference  # difference([(passed, runs, passed, runs), ...]) -> (points, low, high)
        rng = random.Random(7)
        rates = [0.95, 0.95, 0.9, 0.6, 0.8, 0.99, 0.5]

        def share_worse(drop, rounds=1500):
            def passed(rate):
                return sum(rng.random() < rate for _ in range(5))
            found = [difference([(passed(p), 5, passed(max(0, p - drop)), 5) for p in rates]) for _ in range(rounds)]
            for points, low, high in found:
                self.assertTrue(-100 <= low <= points <= high <= 100 and high - low > 1, (points, low, high))
            return sum(high < 0 for _, _, high in found) / rounds

        self.assertLess(share_worse(0), 0.03)
        self.assertGreater(share_worse(0.4), 0.95)


class InputTest(CompareTest):
    def test_unmeasured_runs_count_for_nothing(self):
        records = runs("main", a="3/3") + runs("now", a="3/3") + [run("a", "now", None, cost_usd=9, seconds=900)]
        data = self.data(records)
        self.assertEqual((data["candidate"]["runs"], data["candidate"]["not_measured"]), (3, 1))
        self.assertEqual((data["candidate"]["success_rate"], data["candidate"]["cost_usd"]), (100.0, 0.05))

    def test_tasks_only_one_side_ran_are_listed_and_left_out(self):
        records = (runs("main", a="3/3", gone="0/3") + runs("now", a="3/3", new="0/3", limited="1/1")
                   + [run("limited", "main", None)])
        data = self.data(records)
        self.assertEqual([t["task"] for t in data["tasks"]], ["a"])
        self.assertEqual(sorted((t["task"], t["missing"]) for t in data["not_compared"]),
                         [("gone", "candidate"), ("limited", "baseline"), ("new", "baseline")])
        self.assertEqual((data["baseline"]["success_rate"], data["baseline"]["runs"]), (100.0, 3))

    def test_nothing_in_common_is_an_error(self):
        done = self.compare(runs("main", a="3/3") + runs("now", b="3/3"), code=2)
        self.assertIn("no task", done.stderr.lower())
        self.assertEqual(done.stdout, "")

    def test_several_files_and_exact_versions(self):
        old = self.results(*[{**r, "batch": "b1"} for r in runs("now", a="5/5")], name="old.jsonl")
        new = self.results(*[{**r, "batch": "b2"} for r in runs("now", a="0/5")], name="new.jsonl")
        done = self.evalkit("compare", old, new, "--baseline", "now@b1", "--candidate", "now@b2", "--json")
        data = json.loads(done.stdout)
        self.assertEqual((data["verdict"], data["baseline"]["name"], data["baseline"]["commit"]),
                         ("worse", "now@b1", "now-commit"))

    def test_an_unknown_version_is_an_error(self):
        done = self.evalkit("compare", self.results(run()), "--baseline", "nope", "--candidate", "now")
        self.assertEqual(done.returncode, 2)
        self.assertIn("nope", done.stderr)

    def test_costs_times_and_wrong_claims(self):
        records = [run(version="main", cost_usd=0.1, seconds=10),
                   run(version="main", cost_usd=0.2, seconds=20, repeat=2),
                   run(success=False, verdict="wrongly_passed", cost_usd=0.3)]
        data = self.data(records)
        self.assertEqual((data["baseline"]["cost_usd"], data["baseline"]["seconds"]), (0.15, 15.0))
        self.assertEqual((data["baseline"]["wrongly_passed"], data["candidate"]["wrongly_passed"]), (0, 1))


class WordsTest(CompareTest):
    def test_bad_news_names_the_task_and_the_size(self):
        same = {"a": "5/5", "b": "5/5", "c": "5/5"}
        shown = self.compare(runs("main", **same, broken="5/5") + runs("now", **same, broken="0/5")).stdout
        for words in ("worse", "-25.0", "-43.8", "-0.7", "broken", "main", "now", "4 tasks"):
            self.assertIn(words, shown)

    def test_when_it_cannot_tell_it_says_what_would_help(self):
        same = {"a": "5/5", "b": "5/5", "c": "5/5", "d": "5/5"}
        shown = self.compare(runs("main", **same) + runs("now", **same)).stdout
        self.assertIn("can't tell yet", shown)
        self.assertIn("16", shown)
        self.assertNotIn("better", shown)

    def test_the_formats_page_is_right(self):
        """The example in docs/FORMAT.md has exactly the keys that come out."""
        text = (Path(__file__).parent.parent / "docs/FORMAT.md").read_text()
        example = json.loads(text.split("```json\n")[1].split("```")[0])
        data = self.data(runs("main", a="1/1", b="1/1") + runs("now", a="1/1"))
        self.assertEqual(set(data), set(example))
        for part in ("baseline", "candidate", "difference"):
            self.assertEqual(set(data[part]), set(example[part]))
