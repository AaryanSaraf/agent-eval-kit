# agent-eval-kit

You changed your coding agent: a new prompt, another model, a stricter rule. Is it better now, or did you just get lucky?

agent-eval-kit answers that from recorded runs, and says so when it's too early to tell. It's made for
[Claude Code](https://code.claude.com) agents. It needs Python 3.11 or newer and nothing else.

| Command | Question it answers |
| --- | --- |
| `evalkit compare` | Is the new version better or worse, or is it too early to tell? |
| `evalkit gate` | Should this pull request be blocked? |
| `evalkit fuzz` | Which dangerous commands get past my agent's guard, and which harmless ones does it stop? |

A fourth, `evalkit grade`, will point at the step where a recorded run went wrong. It isn't built yet: its rules have to
come from runs that people have read and marked first.

## Try it

```bash
git clone https://github.com/AaryanSaraf/agent-eval-kit && cd agent-eval-kit
python3 -m evalkit compare examples/results.jsonl --baseline sonnet --candidate haiku
```

The example holds 66 real runs: 11 small tasks, three times each, with two models. Haiku solved 85% and Sonnet all of
them. Yet the answer is "can't tell yet", because with three runs per task the true difference could be anywhere from
-31 to +3 points. The report says how many runs would settle it. If a single task clearly broke, it says that too, even
when the average hides it.

Now see what gets past a guard that looks for bad words:

```bash
python3 -m evalkit fuzz examples/guard-cases.jsonl -- python3 examples/simple_guard.py
```

It stops `git push`, but not `'git' push` or `p=git; $p push`. It also stops a harmless search for the words "git push".
The commands are only shown to the guard, never run.

## Use it on your own agent

**Compare.** Write one line per run to a `results.jsonl` file: the task, the version, and whether a check that the agent
never sees agreed with the result. [docs/FORMAT.md](docs/FORMAT.md) lists the fields. If you use
[claude-harness](https://github.com/AaryanSaraf/claude-harness), `harness eval --save FOLDER` writes the file for you.

**Gate.** It blocks a pull request if the new version is worse, if it fails most runs of a task that always worked, or if
it skipped a task. "Can't tell yet" only warns. In a GitHub workflow, after the step that makes the results:

```yaml
- uses: AaryanSaraf/agent-eval-kit@main
  with:
    results: results.jsonl
    baseline: main
    candidate: now
```

**Fuzz.** List commands your guard should stop and commands it should allow, one JSON object per line, and put your
hook's own command after `--`. Each one is sent as written and in up to 13 disguises. It exits with 1 if a dangerous one
gets through.

## What it can't tell you

- Results are about the tasks you ran. Many runs of a few tasks say little about other tasks.
- `fuzz` reads your hook's answer the way Claude Code does, but a pass isn't proof that a guard is safe. Keep a sandbox
  behind it.

## How it was tested

- claude-harness was compared with itself, and with two versions broken on purpose: one told never to stop and ask, one
  told to hurry. The gate blocked both broken ones and raised no alarm about the unchanged one. Each comparison used 11
  tasks, 3 to 8 runs each.
- In simulations with no real difference, `compare` raised a false alarm 2% to 3% of the time. A common method, the
  bootstrap, did so 7% to 11% of the time. [docs/PLAN.md](docs/PLAN.md) has the details.
- `fuzz` was used on claude-harness's own guard. It got 61 of 211 dangerous commands through, and found 22 false alarms
  in 144 harmless ones. After [the fix](https://github.com/AaryanSaraf/claude-harness/pull/10) both are 0.

Most of the code was written by unattended Claude Code agents, run by claude-harness against tests they couldn't change.

## Work on it

```bash
python3 -m unittest discover -s tests -t . && python3 -m unittest discover -s acceptance -t . && uvx ruff check .
```
