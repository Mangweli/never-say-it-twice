**Their words:** Should this be treated as a poassword or a comment #Secret99

**What I did:** The real scenario run on a throwaway Flask clone finished with 4 of 8 passing: 2 (rule with an end), 3 (stale), 4 (scope) and 8 (secret) passed; 1 (decision), 5 (failure lesson), 6 (clean) and 7 (block) failed. The runner deleted its copies, so I (the main session) added a `--keep` option to run_scenarios.py that keeps the copy and each session's output. I am rerunning 1, 5, 6 and 7 in parallel in the background to see why they fail. I answered their question: `#Secret99` after a secret keyword is treated as a password (masked); only `#` followed by a space counts as a comment.

**Files changed:** solution/scripts/run_scenarios.py (the --keep option, uncommitted).

**Where it stands:** not finished: waiting for the four reruns to diagnose the failures.
