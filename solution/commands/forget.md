---
description: Retire a remembered entry, with a reason
argument-hint: <entry id like r-0001, or words describing it>
---

Retire this entry from project memory: $ARGUMENTS

The CLI is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py"`. If `${CLAUDE_PLUGIN_ROOT}` is empty, find scripts/nsit.py in the plugin folder and tell the user where it was.

1. If the argument is an id (like r-0001), use it. Otherwise run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py" list --json`, find the best match for the words, and confirm the match (id and text) with the user before going on.
2. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py" forget <id> --reason "<the reason the user gave>"`. If the user gave no reason, ask once.
3. Report what was retired.
