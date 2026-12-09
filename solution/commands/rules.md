---
description: List the remembered rules and decisions that apply here, with their reasons
argument-hint: [file or folder] [--all]
---

Show the project memory. Arguments: $ARGUMENTS

The CLI is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py"`. If `${CLAUDE_PLUGIN_ROOT}` is empty, find scripts/nsit.py in the plugin folder and tell the user where it was.

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py" list`. If the user named a file or folder, add `--path <that path>`. If they asked for everything (including retired), add `--all`.

Present each entry as: id, kind, text, why, source, scope, ends_when, status.
