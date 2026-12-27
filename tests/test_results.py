"""Reading saved runs."""
from pathlib import Path

from evalkit import results
from tests.support import KitTest, run


class LoadTest(KitTest):
    def load(self, *records):
        return results.load([Path(self.results(*records))])

    def test_reads_what_the_harness_saves(self):
        [one] = self.load(run("easy", "now", True, cost_usd=0.07))
        self.assertEqual((one.task, one.version, one.success, one.cost_usd), ("easy", "now", True, 0.07))
        self.assertEqual(one.recording, self.base / "recordings/b1/easy-1")

    def test_a_run_without_a_recording_can_be_read(self):
        record = run()
        del record["recording"]
        [one] = self.load(record)
        self.assertIsNone(one.recording)

    def test_a_damaged_line_is_named_and_never_skipped(self):
        for bad in ({"task": "easy"}, run(verdict="great"), run(success=False, verdict="right"), run(task=3)):
            with self.assertRaisesRegex(results.BadInput, r"results\.jsonl, line 2"):
                self.load(run(), bad)
        path = self.base / "cut.jsonl"
        path.write_text('{"task": "ea')
        with self.assertRaisesRegex(results.BadInput, "line 1"):
            results.load([path])
        with self.assertRaisesRegex(results.BadInput, "cannot read"):
            results.load([self.base / "missing.jsonl"])


class SelectTest(KitTest):
    def pick(self, name, *records):
        return [r.batch for r in results.select(results.load([Path(self.results(*records))]), name)]

    def test_by_version_and_by_batch_or_commit(self):
        records = [run(version="now"), run(version="main"), run(version="now", batch="b2")]
        self.assertEqual(self.pick("now", *records), ["b1", "b2"])
        self.assertEqual(self.pick("now@b2", *records), ["b2"])
        self.assertEqual(self.pick("main@main-commit", *records), ["b1"])
        self.assertEqual(self.pick("HEAD@{1}", run(version="HEAD@{1}")), ["b1"])

    def test_an_unknown_version_lists_the_known_ones(self):
        with self.assertRaisesRegex(results.BadInput, "main, now"):
            self.pick("nwo", run(version="now"), run(version="main"))

    def test_two_commits_are_never_mixed(self):
        records = [run(commit="aaa"), run(commit="bbb", batch="b2")]
        with self.assertRaisesRegex(results.BadInput, "now@bbb"):
            self.pick("now", *records)
        self.assertEqual(self.pick("now@aaa", *records), ["b1"])
