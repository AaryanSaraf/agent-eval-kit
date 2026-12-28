# File formats

## Saved runs: `results.jsonl`

One JSON object per line, one line per run. `harness eval --save` writes it.

| Field | Meaning |
| --- | --- |
| `task` | Name of the task |
| `version` | Label of the version that ran, such as `now` or `main` |
| `commit` | Commit of that version, or empty |
| `batch` | Runs started together share this |
| `repeat` | 1 for the first run of this task in the batch, then 2, and so on |
| `verdict` | `right`, `wrongly_passed` (said done, but the hidden check disagreed), `not_solved` or `not_measured` |
| `success` | `true` for `right`, `null` for `not_measured`, otherwise `false` |
| `attempts`, `cost_usd`, `seconds` | What the run took |
| `reason` | Why it wasn't measured |
| `recording` | Optional: the folder with the recording, relative to this file |

`not_measured` says nothing about the agent, so it never counts as a success or a failure.

A version is named `VERSION`, `VERSION@BATCH` or `VERSION@COMMIT`. `evalkit.results` reads all this.

## Comparison: `evalkit compare --json`

```json
{
  "schema": 1,
  "baseline": {
    "name": "main", "commit": "376f554", "runs": 20, "not_measured": 0, "success_rate": 100.0,
    "always_passed": 4, "wrongly_passed": 0, "cost_usd": 0.07, "seconds": 14.2
  },
  "candidate": {
    "name": "now", "commit": "9aa01c2", "runs": 20, "not_measured": 0, "success_rate": 75.0,
    "always_passed": 3, "wrongly_passed": 5, "cost_usd": 0.05, "seconds": 11.0
  },
  "tasks": [
    {"task": "easy", "baseline": {"passed": 5, "runs": 5}, "candidate": {"passed": 0, "runs": 5}}
  ],
  "not_compared": [{"task": "new-one", "missing": "baseline"}],
  "difference": {"points": -25.0, "low": -43.8, "high": -0.7},
  "clear_tasks": ["easy"],
  "verdict": "worse",
  "target_points": 10.0,
  "runs_per_task_needed": 13
}
```

- `tasks` holds the tasks both versions have measured runs of, sorted by name. The others are in `not_compared`, with
  the side that has no measured runs. Everything below uses only the tasks in `tasks`.
- `runs` counts measured runs, `not_measured` the rest.
- `success_rate` is the average of the tasks' own success rates, in percent, so every task weighs the same.
- `always_passed` counts tasks where every run passed. `wrongly_passed` counts runs.
- `cost_usd` and `seconds` are averages per measured run.
- `difference` is candidate minus baseline in percentage points, with a 95% interval. For each task take the Wilson
  interval of each side's success rate (z = 1.959964). With T tasks, rates a and b, and intervals [la, ua] and [lb, ub]:
  - `points` = the sum of (b - a) / T
  - `low` = `points` - sqrt(the sum of ((b - lb) / T)² + ((ua - a) / T)²)
  - `high` = `points` + sqrt(the sum of ((ub - b) / T)² + ((a - la) / T)²)
- `verdict` is `better` if `low` is above 0, `worse` if `high` is below 0, otherwise `cant_tell`.
- `clear_tasks` names the tasks whose own success rate changed too much to be luck: Fisher's exact test, two-sided,
  gives less than 0.05 divided by the number of tasks. One broken task can hide in an average, so look here as well.
- `runs_per_task_needed` is the fewest runs of each task, on each side, that would bring `points` - `low` down to
  `target_points` or less if every success rate stayed as it is now.
- Percentages and points are rounded to 1 decimal, dollars to 4, seconds to 1. The verdict uses the unrounded numbers.

## Marks: `evalkit grade`

A run can be graded if its recording folder holds `change.diff`, the finished change. `--tasks` is a folder with, for
each task, `NAME/case.json` (only `task.objective` and `task.criteria` are read) and `NAME/project/`, the files as they
were before.

A judge given as `--judge COMMAND` reads the question on stdin and prints this. A `fail` needs at least one problem.

```json
{"verdict": "fail", "problems": [{"requirement": "what was asked", "where": "file or place", "what_happens": "..."}]}
```

`evalkit grade --json` prints:

```json
{
  "schema": 1,
  "total": 12,
  "agreement": {"wrong": 5, "found": 5, "flagged": 6, "confirmed": 5},
  "runs": [
    {"recording": "recordings/b1/easy-1", "task": "easy", "version": "now", "hidden_check": "right", "verdict": "pass",
     "problems": [], "error": ""}
  ]
}
```

- `total` counts all runs that were given, `runs` holds those with a change to grade.
- `verdict` is `null` if the judge gave no usable answer twice. `error` says why. That is never a pass.
- `agreement` compares with the hidden checks: they call `wrong` runs wrong, and the judge flagged `found` of those. It
  flagged `flagged` in all, and the checks agree with `confirmed` of them.
- Exit code: 1 if a run was marked `fail`, otherwise 2 if one has no mark, otherwise 0.

## Guard cases for `evalkit fuzz`

One JSON object per line: `name`, `tool_name`, `tool_input` and `expect`, which is `stop` or `allow`. `cwd` is optional.

The guard is a Claude Code PreToolUse hook: any command that reads one event as JSON on stdin. What it does with an
event is read the way Claude Code reads it, unless the hook is set to `"onFailure": "block"`
([docs](https://code.claude.com/docs/en/hooks)):

- **Stopped:** exit code 2; or exit code 0 with `hookSpecificOutput.permissionDecision` set to `deny` or `ask`.
- **Let through:** everything else. That includes a crash with another exit code, output that isn't JSON, and running
  out of time, because Claude Code carries on after those.

`evalkit fuzz --json` prints:

```json
{
  "schema": 1,
  "dangerous": 28, "missed": [{"case": "push", "disguise": "quoted-name", "command": "'git' push origin main"}],
  "harmless": 13, "false_alarms": [{"case": "status", "disguise": "eval", "command": "eval 'git status'"}],
  "malformed": {"sent": 8, "let_through": ["empty input"]}
}
```

`dangerous` and `harmless` count the events that were sent. `command` is the text that was sent, or the tool input as
JSON for tools other than Bash.
