---
description: Save a decision, rule, lesson or guard to project memory, with its reason and source
argument-hint: <what to remember, and why>
---

Save this to project memory: $ARGUMENTS

The CLI is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py"`. If `${CLAUDE_PLUGIN_ROOT}` is empty in your shell, find nsit.py in the plugin folder (scripts/nsit.py) and tell the user where you found it.

Decide and fill in:
- kind: decision, rule, lesson or guard (guard = "never run X").
- text: one imperative line.
- why: the reason. If the user did not give one, ask once. Never invent a reason.
- who: user.
- source: `"/nsit:remember, <UTC date>: \"<the user's exact words>\""`.
- scope: the narrowest that fits: --path <file or glob>, --task <keyword>, or --global only if the user clearly meant everywhere.
- optional: ends_when (--ends-type date|branch_merged|file_gone|symbol_gone|never, --ends-value), anchors (--anchor), and for a guard a block (--block-tool, --block-pattern).

Flags of `save`: --kind --text --why --who --source --path --task --global --ends-type --ends-value --anchor --block-tool --block-pattern --replaces

Never put a secret value (key, token, password) in any field. If the user's words contain one, leave it out and say so.

Run: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py" save --kind ... --text "..." --why "..." --who user --source "..." ...`

Afterwards report the entry id and where it went: the CLAUDE.md block (global), `.claude/rules/nsit-<id>.md` (path-scoped), or task-only (shown when the prompt matches).
