# Plan

| Command | Question it answers |
| --- | --- |
| `evalkit compare` | Is the new version better, worse, or is it too early to tell? |
| `evalkit gate` | Should this pull request be blocked? |
| `evalkit fuzz` | Which dangerous commands get past the agent's guard hook, and which harmless ones does it stop? |
| `evalkit grade` | What did a finished run get wrong, and where? |

All four are built. Before `grade` could go in, it had to catch at least 80% of the runs a hidden check calls wrong, and
at least 80% of what it flags had to be real.

## Choices

- **The result counts, not the route.** A hidden check decides whether a run succeeded. Rules about steps cover only
  musts, because matching one expected route rejects many good runs ([study](https://arxiv.org/abs/2504.08942)).
- **"Can't tell yet" is an answer.** Small samples are the normal case here.
- **Intervals come from Wilson intervals per task, combined, not from a bootstrap.** When every run of a task passes, a
  bootstrap says "±0". In simulations with no real difference (4 to 20 tasks, 3 to 10 runs each) it raised a false alarm
  7% to 11% of the time. The combined interval stayed between 2% and 3%, and found real drops about as often.
- **Results apply to the tasks that ran.** Many runs of few tasks say little about other tasks.
- **A judge has to earn its place.** The labels are the hidden checks' results, so nobody has to mark runs by hand.
  Sonnet 5.6 was tried on 24 runs, then with the same prompt on 98 others: it found all 23 wrong ones there, and 23 of
  its 28 flags were right. Runs that end with a question have no change to mark, so they are left out.
- **A fast classifier wasn't enough.** OpenAI's Decisions API (gpt-6-luna) is about 40 times cheaper. With the same text
  and one question per requirement, on 357 runs kept aside, it found 14 of 28 wrong ones, and 25% of its flags were
  right. Shown less of the project, it found 19, with 28% right. It rated code that only accepts the example in a
  document as *more* general than code that accepts every case. Several wordings were tried on other runs first, and
  these are the results of the best one.
- **The judge gets no tools.** The change was written by an agent, so nothing in it may make the judge act.
