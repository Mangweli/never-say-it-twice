---
description: Tidy project memory: merge duplicates, settle contradictions, propose retiring stale entries
argument-hint: [optional focus]
---

Tidy the project memory. Focus (optional): $ARGUMENTS

Hand this to the `memory-curator` subagent (use the Agent/Task tool with subagent `memory-curator`). It reads the memory through `nsit.py` (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py" list --all --json`) and the lifecycle lint.

Then report what it did and what it proposes. Nothing is retired without the user's explicit yes: ask the user about each proposed retirement.
