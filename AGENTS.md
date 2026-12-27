# agent-eval-kit

## Map

- `evalkit/`: the tool. `cli.py` finds each subcommand's module by name; `results.py` reads saved runs
- `docs/FORMAT.md`: the exact input and output formats. `docs/PLAN.md`: what gets built, and why
- `acceptance/`: the locked tests for each task. Whoever builds a task can't change them
- `tests/`: every other test
- `examples/`: real runs and a weak guard, used by the README and the GitHub checks

<!-- harness:start (managed by `harness init`; edit harness.json instead) -->
## Checks

`harness verify` runs these in order and prints one line if they pass:

- lint: `uvx --offline ruff check .`
- test: `python3 -m unittest discover -s tests -t .`

## Working rules

- Work is done when the checks pass. Say plainly what could not be checked.
- Match the patterns already in the code. Make the smallest change that does the job.
- Fix the cause of a failure. Never skip, delete or loosen a check to get past it.
<!-- harness:end -->

## Learned rules

<!-- Add a rule only after a real failure, and say what went wrong:
     - Never comment out a failing test; fix or delete it. (2026-01-05: hid a broken login)
     First try to make it a lint rule, test or hook. Delete rules that stop earning their place. -->
