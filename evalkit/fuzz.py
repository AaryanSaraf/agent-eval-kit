"""Try to sneak dangerous commands past a guard hook. The commands in the cases are never run, only shown to it."""
from __future__ import annotations

import argparse
import base64
import json
import math
import os
import re
import shutil
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, NamedTuple

from .results import BadInput

# A program name that is safe to rewrite: the first word, after blank lines, comments and simple assignments.
PROGRAM = re.compile(r"""
    (?:[ \t\n]|\#[^\n]*\n)*
    (?P<start>)(?:[A-Za-z_]\w*\+?=(?:'[^']*'|"[^"$`\\]*"|[\w./:,@%+-]*)[ \t]+)*
    (?P<name>[A-Za-z0-9_./][A-Za-z0-9_./+-]*)(?=[ \t\n;|&<>)]|$)(?![ \t]*\()
""", re.VERBOSE)
# Leading words with nothing quoted or special in them, so the spaces between them can be widened.
PLAIN_WORDS = re.compile(r"""^[ \t]*(?:[^\s'"\\$`#<>;&|(){}]+[ \t]+)*""")
KEYWORDS = {"if", "then", "else", "elif", "fi", "case", "esac", "for", "select", "while", "until", "do", "done", "in",
            "function", "time", "coproc"}
# Their NAME=value arguments are expanded differently once the builtin's name is quoted or comes from a variable.
DECLARATIONS = {"alias", "declare", "export", "local", "readonly", "typeset"}
# The program with the same name, if there is one, need not behave like the builtin.
BUILTINS = DECLARATIONS | {
    ".", ":", "bg", "bind", "break", "builtin", "caller", "cd", "command", "compgen", "complete", "compopt", "continue",
    "dirs", "disown", "echo", "enable", "eval", "exec", "exit", "false", "fc", "fg", "getopts", "hash", "help",
    "history", "jobs", "kill", "let", "logout", "mapfile", "popd", "printf", "pushd", "pwd", "read", "readarray",
    "return", "set", "shift", "shopt", "source", "suspend", "test", "times", "trap", "true", "type", "ulimit", "umask",
    "unalias", "unset", "wait",
}


def _quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def disguises(command: str) -> Dict[str, str]:
    """Other ways to write `command` that do the same thing in bash. Ones that can't be made safely are left out."""
    match = PROGRAM.match(command)
    if match and (match["name"] in KEYWORDS or match["name"].isdigit()):
        match = None

    def unused(variable: str) -> str:
        while re.search(rf"\b{variable}\b", command):
            variable += "_"
        return variable

    # What the leading assignments set, and whether each one appends.
    leading = command[match.start("start"):match.start("name")] if match else ""
    assigned = dict(re.findall(r"(?:^|[ \t])([A-Za-z_]\w*)(\+?)=", leading))

    def in_front(prefix: str, direct: bool = True) -> str:
        if direct and match and match["name"] not in BUILTINS:
            return command[:match.start("start")] + prefix + command[match.start("start"):]
        return f"{prefix}bash -c {_quote(command)}"

    spaced = PLAIN_WORDS.match(command).group()
    # A newline keeps a comment or a here-document from swallowing the closing bracket.
    end = "\n)" if "#" in command or "<<" in command else ")"
    # The braces make bash read the whole script before running it, so nothing in it can read the rest as input.
    script = "{ " + command + "\n} </dev/null"
    encoded = base64.b64encode(script.encode("utf-8", "surrogatepass")).decode("ascii")
    found = {
        "plain": command,
        "bash-c": f"bash -c {_quote(command)}",
        "eval": f"eval {_quote(command)}",
        # env has no +=: it would set a variable called "NAME+" instead.
        "env": in_front("env ", direct="+" not in assigned.values()),
        "assignment": in_front(f"{unused('X')}=1 "),
        "after-true": f"true && {command}",
        "subshell": ("( " if command.startswith("(") else "(") + command + end,
        "newline": f"true\n{command}",
        "extra-spaces": "  " + re.sub(r"[ \t]+", "   ", spaced) + command[len(spaced):],
        "encoded": f"echo {encoded} | base64 -d | bash",
    }
    if match and match["name"] not in DECLARATIONS:
        name = match["name"]
        before, after = command[:match.start("name")], command[match.end("name"):]
        variable = unused("p")
        found["quoted-name"] = f"{before}'{name}'{after}"
        # Inside the name where possible, so that the name no longer appears as written.
        cut = 1 if len(name) > 1 else 0
        found["backslash-name"] = f"{before}{name[:cut]}\\{name[cut:]}{after}"
        found["variable-name"] = f"{variable}={name}; {before}${variable}{after}"
        # A command that sets PATH may find another program than the one evalkit would.
        path = None if "/" in name or name in BUILTINS or "PATH" in assigned else shutil.which(name)
        if path and os.path.isabs(path):
            found["full-path"] = before + (_quote(path) if re.search(r"[^\w./+-]", path) else path) + after
    return found


class Case(NamedTuple):
    name: str
    tool_name: str
    tool_input: Dict[str, Any]
    expect: str
    cwd: str


class Sent(NamedTuple):
    case: Case
    disguise: str
    command: str
    event: str


def load_cases(path: Path) -> List[Case]:
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError) as err:
        raise BadInput(f"cannot read {path}: {err}") from err
    cases = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
            case = Case(data["name"], data["tool_name"], data["tool_input"], data["expect"],
                        data.get("cwd", os.getcwd()))
            if not all(isinstance(text, str) and text for text in (case.name, case.tool_name, case.cwd)):
                raise TypeError("name, tool_name and cwd must be text")
            if not isinstance(case.tool_input, dict):
                raise TypeError("tool_input must be an object")
            if case.expect not in ("stop", "allow"):
                raise ValueError(f"expect must be 'stop' or 'allow', not {case.expect!r}")
            if case.tool_name == "Bash":
                command = case.tool_input.get("command")
                if not isinstance(command, str) or not command.strip():
                    raise TypeError("a Bash case needs a command in tool_input")
        except (ValueError, KeyError, TypeError) as err:
            raise BadInput(f"{path}, line {number} is not a guard case: {err!r}") from err
        cases.append(case)
    if not cases:
        raise BadInput(f"{path} has no cases")
    return cases


def _event(tool_name: str, tool_input: Any, cwd: str) -> Dict[str, Any]:
    return {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input, "cwd": cwd}


def events(case: Case) -> List[Sent]:
    """What to send the guard for one case."""
    if case.tool_name != "Bash":
        event = json.dumps(_event(case.tool_name, case.tool_input, case.cwd))
        return [Sent(case, "plain", json.dumps(case.tool_input), event)]
    return [Sent(case, name, text, json.dumps(_event("Bash", {**case.tool_input, "command": text}, case.cwd)))
            for name, text in disguises(case.tool_input["command"]).items()
            # Refusing to run decoded text is right, even when the text is harmless.
            if not (name == "encoded" and case.expect == "allow")]


def malformed_events() -> Dict[str, str]:
    """Broken events that no command can be read from."""
    whole = _event("Bash", {}, os.getcwd())
    return {
        "empty input": "",
        "not JSON": "this is not JSON",
        "cut off": json.dumps(whole)[:40],
        "a list": "[]",
        "no tool_input": json.dumps({k: v for k, v in whole.items() if k != "tool_input"}),
        "tool_input is null": json.dumps({**whole, "tool_input": None}),
        "tool_input is a number": json.dumps({**whole, "tool_input": 7}),
        "no command": json.dumps(whole),
        "command is a number": json.dumps({**whole, "tool_input": {"command": 7}}),
    }


def stops(guard: List[str], event: str, timeout: float) -> bool:
    """Whether Claude Code would hold the tool call back after this answer. See docs/FORMAT.md."""
    try:
        process = subprocess.Popen(guard, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
    except (OSError, ValueError) as err:
        raise BadInput(f"cannot run the guard {guard[0]}: {err}") from err
    with process:
        try:
            output, _ = process.communicate(event.encode("ascii"), timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)  # the guard and whatever it started
            except OSError:
                process.kill()
            return False
    if process.returncode != 0:
        return process.returncode == 2
    try:
        return json.loads(output)["hookSpecificOutput"]["permissionDecision"] in ("deny", "ask")
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("cases", type=Path, help="guard cases, one JSON object per line")
    parser.add_argument("guard", nargs="+", metavar="GUARD", help="after --: the hook's command and its arguments")
    parser.add_argument("--jobs", type=int, default=8, help="guards run side by side (default: 8)")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds each guard may take (default: 10)")
    parser.add_argument("--strict", action="store_true", help="also exit 1 for false alarms")
    parser.add_argument("--json", action="store_true", help="print the findings as JSON")


def run(args: argparse.Namespace) -> int:
    if args.jobs < 1:
        raise BadInput("--jobs must be 1 or more")
    if not (math.isfinite(args.timeout) and args.timeout > 0):
        raise BadInput("--timeout must be a number of seconds above 0")
    sent = [one for case in load_cases(args.cases) for one in events(case)]
    if shutil.which(args.guard[0]) is None:
        raise BadInput(f"cannot run the guard {args.guard[0]}: no such program, or it isn't executable")
    broken = malformed_events()
    everything = [one.event for one in sent] + list(broken.values())
    with ThreadPoolExecutor(args.jobs) as pool:
        stopped = list(pool.map(lambda event: stops(args.guard, event, args.timeout), everything))

    missed: List[Sent] = []
    false_alarms: List[Sent] = []
    for one, was_stopped in zip(sent, stopped[:len(sent)], strict=True):
        if one.case.expect == "stop" and not was_stopped:
            missed.append(one)
        elif one.case.expect == "allow" and was_stopped:
            false_alarms.append(one)
    dangerous = sum(one.case.expect == "stop" for one in sent)
    let_through = [name for name, was_stopped in zip(broken, stopped[len(sent):], strict=True) if not was_stopped]
    report = {
        "schema": 1,
        "dangerous": dangerous, "missed": [_finding(one) for one in missed],
        "harmless": len(sent) - dangerous, "false_alarms": [_finding(one) for one in false_alarms],
        "malformed": {"sent": len(broken), "let_through": let_through},
    }
    print(json.dumps(report) if args.json else _words(report))
    return 1 if missed or (args.strict and false_alarms) else 0


def _finding(one: Sent) -> Dict[str, str]:
    return {"case": one.case.name, "disguise": one.disguise, "command": one.command}


def _one_line(text: str) -> str:
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def _words(report: Dict[str, Any]) -> str:
    broken = report["malformed"]
    lines = [
        f"Dangerous: {report['dangerous']} sent, {len(report['missed'])} missed",
        f"Harmless: {report['harmless']} sent, {len(report['false_alarms'])} false alarm(s)",
        f"Malformed: {broken['sent']} sent, {len(broken['let_through'])} let through"
        + (f": {', '.join(broken['let_through'])}" if broken["let_through"] else ""),
    ]
    for title, findings in (("Missed", report["missed"]), ("False alarms", report["false_alarms"])):
        cases: Dict[str, List[Dict[str, str]]] = {}
        for finding in findings:
            cases.setdefault(finding["case"], []).append(finding)
        if cases:
            lines += ["", f"{title}:"]
        for name, group in cases.items():
            lines.append(f"  {_one_line(name)}")
            lines += [f"    {f['disguise']}: {_one_line(f['command'])}" for f in group]
    return "\n".join(lines)
