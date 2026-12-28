"""The `evalkit` command. Each subcommand is a module here with `add_arguments(parser)` and `run(args) -> int`."""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import sys
from typing import List, Optional

from .results import BadInput

COMMANDS = {
    "compare": "say whether one version did better or worse than another",
    "gate": "pass or fail a pull request, based on a comparison",
    "fuzz": "try to sneak dangerous commands past a guard hook",
    "grade": "have a second model mark finished runs, and name what went wrong",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evalkit", description=__import__("evalkit").__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, summary in COMMANDS.items():
        if importlib.util.find_spec(f"evalkit.{name}") is None:
            continue  # not built yet
        module = importlib.import_module(f"evalkit.{name}")
        sub = commands.add_parser(name, help=summary, description=module.__doc__)
        module.add_arguments(sub)
        sub.set_defaults(run=module.run)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """0 is good news, 1 is bad news about the agent, 2 means the question couldn't be answered."""
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser().parse_args(argv)
    if "--" in argv and hasattr(args, "guard"):
        # Python 3.11 drops every `--`, even one that belongs to the guard's own command.
        after = argv[argv.index("--") + 1:]
        if [word for word in after if word != "--"] == [word for word in args.guard if word != "--"]:
            args.guard = after
    try:
        return int(args.run(args))
    except BadInput as problem:
        print(f"evalkit: {problem}", file=sys.stderr)
        return 2
