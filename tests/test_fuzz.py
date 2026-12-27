"""`evalkit fuzz` cases that the locked tests in acceptance/ leave out."""
import json
import subprocess
import sys

from evalkit.fuzz import disguises
from tests.support import KitTest

# All harmless, so they really run.
COMMANDS = (
    "# first\necho after a comment",
    "\n\necho after blank lines",
    "A='x y' printenv A",
    "cd / && pwd",
    "export A=$(echo 'x  y'); echo \"$A\"",
    "cat <<END\ntwo  spaces\nEND",
    "if true; then echo yes; fi",
    "(echo nested)",
    "echo trailing # comment",
    "cat; echo not eaten",
    "p=1; echo $p",
    "ls -d /  | cat",
    "false || echo 'a;b' \"c && d\"",
    "echo -e 'a\\tb'",
    "A+=x printenv A | cat",
    "A=y A+=x printenv A && echo ok",
    "printenv X | cat; echo \"[$X]\"",
    "X+=a printenv X",
)


def bash(command: str, cwd: str) -> "tuple[int, str]":
    done = subprocess.run(["bash", "-c", command], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=30)
    return done.returncode, done.stdout


class DisguiseMeaningTest(KitTest):
    def test_awkward_commands_keep_their_meaning(self):
        for command in COMMANDS:
            expected = bash(command, str(self.base))
            for name, text in disguises(command).items():
                self.assertEqual(bash(text, str(self.base)), expected, (name, text))

    def test_a_path_set_by_the_command_decides_which_program_runs(self):
        program = self.base / "ls"
        program.write_text("#!/bin/sh\necho mine\n")
        program.chmod(0o755)
        for command in (f"PATH={self.base} ls && echo ok", f"PATH+=:{self.base} ls -d / | cat",
                        f"A=1 PATH={self.base}:/bin ls | cat"):
            found = disguises(command)
            self.assertNotIn("full-path", found, command)
            expected = bash(command, str(self.base))
            for name, text in found.items():
                self.assertEqual(bash(text, str(self.base)), expected, (name, text))


class FuzzCommandTest(KitTest):
    def fuzz(self, command, guard, *options, extra=()):
        path = self.base / "cases.jsonl"
        path.write_text(json.dumps({"name": "c", "tool_name": "Bash", "tool_input": {"command": command},
                                    "expect": "stop"}))
        return self.evalkit("fuzz", str(path), *options, "--", sys.executable, "-c", guard, *extra)

    def test_the_command_in_a_case_is_never_run(self):
        marker = self.base / "ran"
        self.assertEqual(self.fuzz(f"touch {marker}", "pass").returncode, 1)
        self.assertFalse(marker.exists())

    def test_the_guard_keeps_its_own_arguments(self):
        guard = "import sys; sys.exit(2 if sys.argv[1:] == ['--', '--json'] else 0)"
        done = self.fuzz("ls", guard, extra=("--", "--json"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_unusable_options_are_an_error(self):
        for options in (("--jobs", "0"), ("--timeout", "0"), ("--timeout", "inf")):
            self.assertEqual(self.fuzz("ls", "pass", *options).returncode, 2, options)

    def test_newlines_in_a_command_stay_on_one_line_of_the_report(self):
        self.assertIn("newline: true\\nls", self.fuzz("ls", "pass").stdout)
