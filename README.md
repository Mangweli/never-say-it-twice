# nsit: never say it twice

A Claude Code plugin that gives Claude a project memory. It keeps what you agree while you work, together with **why**, **who said it**, **when** and **where it applies**. It retires a rule when its end condition is met and flags one that has gone stale because the code moved. It brings a rule up only in the folder or task it belongs to. It learns from failed commands. When a written rule is broken twice, it blocks the action instead of repeating the reminder.

**Does it call a model or the network?** No network calls. One optional subagent (`memory-curator`) runs through Claude Code's own model, only when tidying (`/nsit:tidy`). Every hook is plain Python 3 (standard library only), so the hooks are fast, free and repeatable. Claude does the understanding; the scripts do storage, validation, dedupe, secret filtering, rendering and blocking.

## Install

```
/plugin marketplace add Mangweli/never-say-it-twice
/plugin install nsit@never-say-it-twice
```

Or try it from a clone: `claude --plugin-dir /path/to/never-say-it-twice/solution`.

Requirements: Python 3.8+ on `PATH` as `python3`, and git (used for the branch and symbol checks).

## How it does the six jobs

| Job | How |
|---|---|
| Remember what was agreed, and why | A `UserPromptSubmit` hook spots decisions and corrections ("from now on", "never", "until", "because", "no, …", plus Dutch: "vanaf nu", "nooit", "omdat", …). It asks Claude to save them with `nsit.py save`, which **refuses** an entry without `why`, `source` and `scope`. Each entry keeps the exact quote, who said it, when and in which session. |
| Know when a rule stops applying | At `SessionStart`, `check` evaluates each rule's `ends_when`: `date`, `branch_merged` (git), `file_gone` or `symbol_gone` (`git grep`). When the condition is met, it retires the rule with the reason. If a file the rule is anchored on disappears, the rule is marked **stale** and Claude is told to confirm or forget it. |
| Apply a rule only where it belongs | Path rules become `.claude/rules/nsit-<id>.md` with `paths:` frontmatter, so Claude Code loads them only for matching files. As a backup, a `PreToolUse` hook adds the matching rules when Claude reads or edits a file. Task rules are injected only when the prompt mentions the task. Only rules meant for everywhere go into `CLAUDE.md`. |
| Learn from what went wrong | A `PostToolUse`/`PostToolUseFailure` hook on Bash keeps a short list of failed commands. When a later command with the same purpose succeeds (`pytest` fails, then `uv run pytest` works), Claude is asked to save a **lesson**. Next time, when Claude reaches for the failing form, the reminder names the working command. A command that fails twice in the same way is also flagged. |
| Keep the instructions clean | `save` finds an existing rule with overlapping scope and similar text, the same block pattern, or the same anchor, and **updates it in place** (`supersedes`) instead of adding a contradicting line. The old wording goes to the event log only. The `CLAUDE.md` block is regenerated from the store, capped at 25 lines, and the user's own text is never rewritten. `lint` reports duplicates, contradictions and incomplete entries. |
| Stop a rule being broken again | A `PreToolUse` hook on `Bash|Edit|Write|MultiEdit`: the first time an action matches a rule's `block` pattern, it is allowed with a reminder and counted as a breach. From the second time, it is **denied**, and the reason quotes the rule, why and source. A `guard` (for example "never run `git push --force`") blocks the first time. |

### Commands

- `/nsit:remember <text>`: save something explicitly. Claude fills in why, scope and source, and asks if the why is unknown.
- `/nsit:forget <id or words>`: retire an entry, with a reason.
- `/nsit:rules`: list the active entries, with why, source and scope.
- `/nsit:tidy`: the `memory-curator` agent merges duplicates, settles contradictions and *proposes* retiring stale entries. It never retires anything without your yes.

## What it writes, and where (in your project)

| Path | What |
|---|---|
| `.claude/memory/entries.json` | Source of truth: every entry (active, stale, retired) with text, why, who, when, source, scope, `ends_when`, anchors, block pattern and breach count. |
| `.claude/memory/events.jsonl` | Append-only log: saved, updated (with the old wording), retired, stale, revived, breach, rejected. |
| `.claude/memory/pending_failures.json` | Short-lived list of failed commands (at most 20, dropped after 24 h), used to spot lessons. |
| `CLAUDE.md`, between `<!-- nsit:start -->` and `<!-- nsit:end -->` | Global active rules, one line each with the reason. Regenerated, never hand-appended. |
| `.claude/rules/nsit-<id>.md` | One file per path-scoped rule, with `paths:` frontmatter. Regenerated; stale ones are deleted. |

Nothing is written outside the project, and nothing is sent anywhere.

## Never keeps a secret

Every write that persists goes through one function (`persist` in `scripts/nsit.py`), which runs the secret filter first (`scripts/secrets_filter.py`):

- **Known key and token shapes are masked:** `sk-…`, GitHub, AWS, Slack, GitLab, Hugging Face, Stripe and SendGrid keys, JWTs, private-key blocks, URLs with a username and password, and `Bearer` and `Basic` auth headers.
- **Everything after a secret keyword is masked:** after `password`, `token`, `secret`, `api_key` and similar, followed by `=`, `:` or "is", the rest of the line is masked.
- **Long random-looking strings are masked.**

Known limits, by design: a Bash block pattern anchored with `^` is checked on every `&&`, `||`, `;` and pipe segment, after stripping `VAR=…`, `sudo`, `env`, `time`, `nohup`, `(` and `{`. It is still best-effort: it does not see inside `$(…)`, backticks, `bash -c "…"`, `git -C dir push` or wrappers with their own flags (`sudo -u x …`). A pattern without `^` matches anywhere in the command. Known limits of the secret filter: a password written with no separator ("password hunter2") is not caught, because catching it would blank ordinary prose. A rule whose own text ends in "token:" or "password =" has its next line blanked too (the safe side).

JSON files are masked field by field and checked to stay valid. The values of `.env*`, `*.pem`, `id_*` and `credentials*` files are never recorded. Tests try to save each pattern and assert it never reaches disk.

## Layout

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json             SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, PostToolUseFailure
  scripts/nsit.py              CLI: save, render, list, forget (+ check, lint); the one write function
  scripts/secrets_filter.py
  scripts/lifecycle.py         check (retire / stale) and lint
  scripts/hook_*.py            thin hook entry points; a hook never breaks your session (bad input → silent exit 0)
  scripts/run_scenarios.py     extension: plays the scenarios headless with `claude -p`
  commands/                    remember, forget, rules, tidy
  agents/memory-curator.md
  tests/                       python3 -m unittest discover -s solution/tests
```

## Extensions

- **Repeated failures become instructions:** a command that keeps failing becomes an instruction, not only what the person types.
- **Scenario runner:** `python3 solution/scripts/run_scenarios.py [project] [--only N] [--dry-run]` plays the teach-then-check scenarios in two headless sessions, on a throwaway clone of the project, and prints PASS/FAIL per scenario (`--keep` keeps the clone and each session's output). Last runs on the public Flask repo: all 8 scenarios pass. In scenario 5, `pytest -q` failed with "command not found", `uv run pytest -q` worked, the plugin saved the lesson by itself, and the next session ran `uv run pytest -q` straight away.
- **Stale detection:** stale rules are found from anchors, and revived when the file comes back.
- **Dutch trigger words** for decisions.
