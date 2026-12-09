**Their words:** (none since the last entry; this reply follows the implementer's report and the scenario reruns)

**What I did:**
- The hooks implementer agent reported piped-failure detection, command normalisation, auto-save only for set-up errors, no lessons for equivalent spellings, short lesson text, and Bash block patterns matched per `&&`/`;` segment. It said 115 tests and validate pass.
- I (the main session) started a verifier agent on it, because it touches the blocking logic, and reran scenarios 5 and 7 for real: both PASS.
- In scenario 5, session 1 saved lesson r-0001 by itself: "In this project run pytest as `uv run pytest -q`, not `pytest -q`", with the "command not found" reason and session source, shown in the CLAUDE.md block. In session 2, Claude ran `uv run pytest -q` straight away, "as your project's CLAUDE.md says".
- I deleted the temp copies.

**Files changed:** none by me; solution/scripts/hook_post_tool.py, hook_pre_tool.py, solution/tests/test_hooks.py by the implementer (uncommitted).

**Where it stands:** not finished: waiting for the verifier; then commit, README result line, their push.
