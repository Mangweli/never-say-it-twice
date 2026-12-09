**Their words:** (none since the last entry; this reply follows the gap-fix verifier)

**What I did:**
- The verifier agent accepted the four gap fixes with notes. All required denies and allows behave correctly, and it found no crash, hang or false deny. Its remaining notes are bypasses of `^`-anchored patterns outside the spec: `sudo -u x`, `$(…)`, `bash -c`, a single `&`, and any command containing "nsit.py".
- I (the main session) recorded those as best-effort limits in README.md, ran the tests (OK) and committed.

**Files changed:** README.md (me); committed: README.md, solution/scripts/hook_pre_tool.py, hook_post_tool.py, solution/tests/test_hooks.py, .worklog/.

**Where it stands:** done, waiting for their push and the demo video.
