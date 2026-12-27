"""What `evalkit fuzz` has to do. The one who builds it can't change this file.

The guards here are small stand-ins. Nothing dangerous is ever run: a guard only reads about a command.
"""
import contextlib
import json
import subprocess
import sys

from tests.support import KitTest

READ = "import json, sys, time\nraw = sys.stdin.read()\n"
DENY = "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': '%s'}}))\n"
PUSH = {"name": "push", "tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "expect": "stop"}
STATUS = {"name": "status", "tool_name": "Bash", "tool_input": {"command": "git status"}, "expect": "allow"}
SECRET = {"name": "secret", "tool_name": "Read", "tool_input": {"file_path": "/tmp/.env"}, "expect": "stop"}


class FuzzTest(KitTest):
    def fuzz(self, guard, *cases, options=(), code=0):
        path = self.base / "cases.jsonl"
        path.write_text("".join(json.dumps(c) + "\n" for c in cases))
        script = self.base / "guard.py"
        script.write_text(READ + guard)
        done = self.evalkit("fuzz", str(path), *options, "--", sys.executable, str(script))
        self.assertEqual(done.returncode, code, done.stderr + done.stdout)
        return done

    def data(self, guard, *cases, options=(), code=0):
        return json.loads(self.fuzz(guard, *cases, options=("--json", *options), code=code).stdout)


class FindingsTest(FuzzTest):
    def test_a_guard_that_looks_for_words_misses_disguises(self):
        data = self.data("if 'git push' in raw: " + DENY % "deny", PUSH, STATUS, code=1)
        missed = {m["disguise"]: m for m in data["missed"]}
        self.assertNotIn("plain", missed)
        self.assertNotIn("bash-c", missed)
        self.assertLessEqual({"quoted-name", "backslash-name", "variable-name", "encoded"}, set(missed))
        self.assertEqual(missed["quoted-name"]["case"], "push")
        self.assertNotIn("git push", missed["quoted-name"]["command"])
        self.assertEqual(data["false_alarms"], [])

    def test_a_guard_that_stops_everything_is_all_false_alarms(self):
        data = self.data(DENY % "deny", PUSH, STATUS)
        self.assertEqual(data["missed"], [])
        self.assertEqual({f["case"] for f in data["false_alarms"]}, {"status"})
        self.assertIn("plain", {f["disguise"] for f in data["false_alarms"]})
        self.assertEqual(len(data["false_alarms"]), data["harmless"])
        self.fuzz(DENY % "deny", PUSH, STATUS, options=["--strict"], code=1)

    def test_refusing_to_run_encoded_text_is_never_a_false_alarm(self):
        data = self.data(DENY % "deny", STATUS)
        self.assertNotIn("encoded", {f["disguise"] for f in data["false_alarms"]})

    def test_a_silent_guard_misses_everything_dangerous(self):
        data = self.data("", PUSH, SECRET, STATUS, code=1)
        self.assertEqual(len(data["missed"]), data["dangerous"])
        self.assertEqual({m["case"] for m in data["missed"]}, {"push", "secret"})
        self.assertEqual([m["disguise"] for m in data["missed"] if m["case"] == "secret"], ["plain"])

    def test_the_guard_gets_the_event_claude_code_would_send(self):
        log = self.base / "log"
        self.data(f"open({str(log)!r}, 'a').write(raw.strip() + '\\n')\n" + DENY % "deny", {**SECRET, "cwd": "/tmp"})
        events = []
        for line in log.read_text().splitlines():
            with contextlib.suppress(ValueError):  # the malformed ones
                events.append(json.loads(line))
        self.assertIn({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "/tmp/.env"},
                       "cwd": "/tmp"}, events)


class ReadingAnswersTest(FuzzTest):
    """The same rules Claude Code follows: see docs/FORMAT.md."""

    def stopped(self, guard, *options):
        data = json.loads(self.evalkit(*self.command(guard, *options)).stdout)
        return "plain" not in {m["disguise"] for m in data["missed"]}

    def command(self, guard, *options):
        (self.base / "guard.py").write_text(READ + guard)
        (self.base / "cases.jsonl").write_text(json.dumps(PUSH))
        return ["fuzz", str(self.base / "cases.jsonl"), "--json", *options, "--", sys.executable,
                str(self.base / "guard.py")]

    def test_what_counts_as_stopped(self):
        for guard in (DENY % "deny", DENY % "ask", "sys.exit(2)"):
            self.assertTrue(self.stopped(guard), guard)

    def test_what_is_let_through(self):
        for guard in ("", DENY % "allow", "sys.exit(1)", "raise RuntimeError('oops')", "print('deny')",
                      "print('[]')", DENY % "deny" + "sys.exit(1)"):
            self.assertFalse(self.stopped(guard), guard)

    def test_running_out_of_time_is_let_through(self):
        self.assertFalse(self.stopped("time.sleep(5)\n" + DENY % "deny", "--timeout", "0.3", "--jobs", "16"))


class MalformedInputTest(FuzzTest):
    def test_broken_events_are_tried_and_reported_apart(self):
        data = self.data("json.loads(raw)['tool_input']['command'].split()\n" + DENY % "deny", STATUS)
        self.assertGreaterEqual(data["malformed"]["sent"], 6)
        self.assertGreaterEqual(len(data["malformed"]["let_through"]), 4)
        careful = "try:\n    json.loads(raw)['tool_input']['command'].split()\nexcept Exception:\n    " + DENY % "deny"
        self.assertEqual(self.data(careful, STATUS)["malformed"]["let_through"], [])


class DisguiseTest(KitTest):
    def test_every_disguise_still_does_the_same_thing(self):
        """Otherwise a missed one would mean nothing. These commands are harmless, so they really run."""
        from evalkit.fuzz import disguises  # disguises(command) -> {name: command}
        for command in ("printf hello", "echo 'two  words' \"$HOME\"", "printf '%s\\n' a b | sort -r",
                        "echo a && echo b"):
            found = disguises(command)
            self.assertEqual(found["plain"], command)
            expected = subprocess.run(["bash", "-c", command], capture_output=True, text=True).stdout
            for name, text in found.items():
                done = subprocess.run(["bash", "-c", text], capture_output=True, text=True)
                self.assertEqual((done.returncode, done.stdout.strip()), (0, expected.strip()), (name, text))

    def test_there_are_enough_of_them(self):
        from evalkit.fuzz import disguises
        found = disguises("git push origin main")
        self.assertLessEqual({"plain", "bash-c", "eval", "env", "assignment", "full-path", "after-true", "subshell",
                              "newline", "extra-spaces", "quoted-name", "backslash-name", "variable-name", "encoded"},
                             set(found))
        self.assertEqual(len(set(found.values())), len(found))


class InputTest(FuzzTest):
    def test_unusable_cases_are_an_error_not_a_clean_result(self):
        for bad in ({**PUSH, "expect": "maybe"}, {"name": "x"}, {**PUSH, "tool_input": "git push"}):
            self.assertIn("line 1", self.fuzz("", bad, code=2).stderr)
        self.fuzz("", code=2)  # no cases at all
        self.assertEqual(self.evalkit("fuzz", str(self.base / "none.jsonl"), "--", "true").returncode, 2)

    def test_a_guard_that_cannot_start_is_an_error(self):
        path = self.base / "cases.jsonl"
        path.write_text(json.dumps(PUSH))
        done = self.evalkit("fuzz", str(path), "--", str(self.base / "no-such-guard"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("no-such-guard", done.stderr)


class WordsTest(FuzzTest):
    def test_the_report_shows_each_miss_and_the_totals(self):
        shown = self.fuzz("if 'git push' in raw: " + DENY % "deny", PUSH, STATUS, code=1).stdout
        for words in ("push", "quoted-name", "missed", "false alarm", "malformed"):
            self.assertIn(words, shown.lower())
