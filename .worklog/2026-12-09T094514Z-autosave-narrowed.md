**Their words:** (none since the last entry; this reply follows the auto-save verifier)

**What I did:** The verifier agent accepted the lesson auto-save with notes. It found no secret leak and no deny path, but showed it could save junk lessons:
- after a real test failure that was fixed;
- for `python3` vs `python` and `X` vs `./X`;
- with very long lesson lines.

I (the main session) sent the hooks implementer an addendum:
- save automatically only for set-up errors (exit 127, "command not found", "No module named", …), and otherwise only suggest;
- no lesson for equivalent spellings;
- truncate commands in the lesson text to 80 characters.

**Files changed:** none by me.

**Where it stands:** not finished: waiting for the implementer, then a verifier round, a scenario 5 rerun, commit and their push.
