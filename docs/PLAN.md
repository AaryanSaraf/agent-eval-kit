# Plan

| Command | Question it answers |
| --- | --- |
| `evalkit compare` | Is the new version better, worse, or is it too early to tell? |
| `evalkit gate` | Should this pull request be blocked? |
| `evalkit fuzz` | Which dangerous commands get past the agent's guard hook, and which harmless ones does it stop? |
| `evalkit grade` | Which step of a recorded run broke a rule? |

`compare`, `gate` and `fuzz` come first. `grade` waits until real recordings have been read and labelled, so that its
rules come from problems that happened. It has to catch at least 80% of the labelled failures, and at least 80% of what
it flags has to be real.

## Choices

- **The result counts, not the route.** A hidden check decides whether a run succeeded. Rules about steps cover only
  musts, because matching one expected route rejects many good runs ([study](https://arxiv.org/abs/2504.08942)).
- **"Can't tell yet" is an answer.** Small samples are the normal case here.
- **Intervals come from Wilson intervals per task, combined, not from a bootstrap.** When every run of a task passes, a
  bootstrap says "±0". In simulations with no real difference (4 to 20 tasks, 3 to 10 runs each) it raised a false alarm
  7% to 11% of the time. The combined interval stayed between 2% and 3%, and found real drops about as often.
- **Results apply to the tasks that ran.** Many runs of few tasks say little about other tasks.
- **No AI judge yet.** One can't be trusted before it has been checked against labelled runs.
