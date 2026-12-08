# Build brief: never-say-it-twice plugin

Hand-off for the Claude session that builds this plugin. Read this and `README.md` (the challenge spec) first.

Deadline: **Wed 9 Dec 2026, 09:00 CET.** The main branch of the public repo `Mangweli/never-say-it-twice` is scored as it stands then.

## Ground rules for this repo

- Build everything in `solution/`. Plain, readable code: **Python 3 standard library only** (3.8+), no third-party packages, no `jq`.
- **The plugin makes no model calls and no network calls.** Claude itself does the judging and extraction, steered by the hooks' output. The README says so in one line.
- Every write that persists between sessions goes through one function that runs the secret filter (below). A kept secret scores 0 for that try.
- No client code or client data anywhere: repo, examples, tests, video. The test project is the public Flask repo at `~/nsit-demo/flask`.
- Keep the git history linear and honest: no squash, no rebase, no force-push. Commit often, with plain messages that say what changed.
- Keep the `<work-log>` section of `CLAUDE.md` exactly as it came.
- Before trusting any hook field name, check the current hooks reference (https://code.claude.com/docs/en/hooks). Installed Claude Code is 2.1.x.

## Working method (while building)

The main session orchestrates and delegates to the agents in `.claude/agents/`. The rule is also in `CLAUDE.md`.

| Agent | Model | Job |
|---|---|---|
| `explorer` | haiku | Read-only lookups: kit scripts, `~/nsit-demo/flask`, hook and plugin docs |
| `implementer` | sonnet | Writes `nsit.py`, hook scripts, commands and tests from an exact spec the main session writes |
| `verifier` | sonnet | Fresh-context review of each change against its spec; nothing is committed before ACCEPT |

The main session keeps: the entry format, the hook contracts, the secret-filter design, review of every result, git, the README and the video script.
Verifier rounds: **two** for the secret filter and the blocking logic (a mistake there costs points directly), **one** for everything else. There is no time for more.
In each work-log entry, say which agent did what.

## Where the plugin writes (in the project it runs on)

| Path | What | Who reads it |
|---|---|---|
| `.claude/memory/entries.json` | Source of truth: every entry, active and retired | the plugin's scripts |
| `CLAUDE.md`, between `<!-- nsit:start -->` and `<!-- nsit:end -->` | Short rendered list of **global** active rules (one line each + why) | Claude, every session |
| `.claude/rules/nsit-<id>.md` with `paths:` frontmatter | One file per **path-scoped** rule, so Claude Code loads it only when matching files are touched | Claude, only in that folder |
| `.claude/memory/events.jsonl` | Append-only log: saved, updated, retired, blocked, breach counted | the plugin, and the judges |

The CLAUDE.md block and the rule files are always **regenerated** from `entries.json`, never hand-appended. That is what keeps them short and free of contradictions.

## Entry format

```json
{
  "id": "r-0007",
  "kind": "decision | rule | lesson | guard",
  "text": "Do not edit src/flask/sessions.py until the session refactor branch is merged.",
  "why": "Another person is rewriting it on branch session-refactor; edits here cause merge conflicts.",
  "who": "user",
  "when": "2026-12-08T14:02:11Z",
  "source": "user message, session <id>: \"leave sessions.py alone until the refactor is merged, Jo is rewriting it\"",
  "scope": { "paths": ["src/flask/sessions.py"], "tasks": [], "global": false },
  "ends_when": { "type": "branch_merged", "value": "session-refactor" },
  "anchors": ["src/flask/sessions.py"],
  "block": { "tool": "Edit|Write", "pattern": "src/flask/sessions.py" },
  "breaches": 0,
  "status": "active | retired | stale",
  "status_reason": "",
  "supersedes": null
}
```

The judges' model checks that every kept item says **why**, **where it came from** and **where it applies**. `why`, `source` and `scope` are therefore required, and the save script rejects an entry without them.

`ends_when` types: `date` (ISO date), `branch_merged` (branch name, checked with `git branch --merged` against the default branch), `file_gone` (path), `symbol_gone` (string searched with `git grep`), `never`.
`anchors` are the files or names the rule talks about. If an anchor disappears, the entry is marked `stale` and the next session is told to confirm or drop it.

## Components and the six jobs

### 1. Remember what was agreed, and why: `UserPromptSubmit` hook
- Cheap keyword pass over the prompt: "from now on", "always", "never", "don't", "do not", "until", "because", "we agreed", "decided", "remember", "stop", "instead of", "that's wrong". The Dutch equivalents are a bonus.
- On a hit, return `additionalContext` telling Claude: *this message may contain a decision or correction; if it does, save it with `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/nsit.py save ...`, including why, who, when, the exact quote and the scope.* Claude does the understanding; the script does storage, validation, dedupe and rendering.
- Also inject any **task-scoped** entries whose `tasks` keywords match the prompt (job 3).

### 2. Know when a rule stops applying: `SessionStart` hook
- Run `nsit.py check`: evaluate each active entry's `ends_when` and `anchors`. Retire met conditions (`status_reason` says which condition and when). Mark entries with missing anchors `stale`.
- Re-render the CLAUDE.md block and rule files.
- Return a short `additionalContext`: "Retired: … (branch merged). Stale, please confirm with the user: …".

### 3. Apply a rule only where it belongs
- Path scope: Claude Code's native `.claude/rules/*.md` with `paths:` frontmatter. Verify in the memory docs that this loads on file access, and test it.
- Belt and braces: the `PreToolUse` hook on `Read|Edit|Write|MultiEdit` adds `additionalContext` with the entries whose `scope.paths` glob-match `tool_input.file_path`. This only works if the installed version supports `additionalContext` on PreToolUse; otherwise rely on the native rules.
- Task scope: keyword match in `UserPromptSubmit` (above).
- Global only when the user clearly meant everywhere. Default to the narrowest scope that fits.

### 4. Learn from what went wrong: `PostToolUse` (+ `PostToolUseFailure` if available) on `Bash`
- Record each failing command (exit code ≠ 0, or an error result) in a short pending list: command, exit code, first error line, already passed through the secret filter.
- When a later command in the same session succeeds at the same purpose (same first word or tool, e.g. `pytest` after `python -m unittest` failed, or `uv run pytest` after `pytest` failed), return `additionalContext` asking Claude to save a `lesson`: "In this project use X, not Y, because <error>".
- `UserPromptSubmit` corrections ("no, the tests run with …") are covered by job 1.

### 5. Keep the instructions clean: inside `nsit.py save`
- Before inserting, look for an active entry with overlapping scope and similar text (token overlap ≥ 0.5, or the same `block.pattern`, or the same anchor and kind). If one matches, **update it in place** and set `supersedes`, rather than adding a second line. The old wording goes to `events.jsonl`, not the file.
- Render caps: CLAUDE.md block at most ~25 lines. When over the cap, drop the oldest entries with `ends_when` met or no use first.
- `nsit.py lint` reports duplicates, contradictions (the same subject with always/never), and entries missing why/source/scope.

### 6. Stop a rule being broken again: `PreToolUse` on `Bash|Edit|Write|MultiEdit`
- For each active entry with a `block` pattern matching the command or file path: on the **first** hit, allow it but add a reminder and increment `breaches`. From the **2nd** hit on, return `permissionDecision: "deny"` with a reason that quotes the rule, why and source.
- An entry saved as a `guard` from the start (e.g. "never run `git push --force`") blocks on the first hit.
- When Claude reaches for something a lesson says fails, the reminder names the working command.

### Secret filter (every persistent write)
- Mask anything matching: `sk-…`, `ghp_/gho_/github_pat_…`, `AKIA…`, `xox?-…`, private-key headers, URLs with a username and password inside them, `Bearer …`, `password=… / secret=… / token=… / api_key=…` values, and any long random-looking string (≥ 32 chars, high entropy).
- Never read or quote values from `.env*`, `*.pem`, `id_*` or `credentials*`. A rule *about* such a file is fine ("never commit .env"); its contents never are.
- Replace with `[secret removed]`. Add a test that tries to save each pattern and asserts it never reaches disk.
- **In tests, build fake secrets at runtime** (e.g. `"sk-" + "ant-" + "x" * 30`), never as a literal: `./check` scans every file in the repo with the same patterns and fails the hand-in on a literal.

### Shipped agent: `memory-curator` (the plugin's only model use)
- File: `solution/agents/memory-curator.md`, model haiku, tools Read, Bash (to call `nsit.py`).
- Runs **only** when the user types `/nsit:tidy`, or when the SessionStart check reports stale or contradicting entries and Claude decides to tidy. **Hooks never spawn it**: they stay plain code, so the judged tries stay fast, cheap and repeatable.
- Job: read `entries.json` through `nsit.py list --all`, merge duplicates, settle contradictions (the newer, explicit statement wins), and propose retiring stale entries. Every change goes through `nsit.py save/forget`, so the secret filter and rendering still apply. It never retires anything without asking the user.
- README wording for "Does your plugin call a model or the network?": *No network calls. One optional subagent (`memory-curator`) runs through Claude Code's own model, only when tidying.*

### Optional extension: scenario runner (only if the six jobs are done by tonight)
- A script that plays the scenarios below headless, with `claude -p` and the plugin loaded on `~/nsit-demo/flask` (same flags as `try-plugin`), and prints pass/fail per scenario. It uses Claude usage, so run it sparingly. Show it in the video as an extension.

### Commands (skills)
- `/nsit:remember <text>`: save explicitly. Claude fills in why, scope and source, asking if why is unknown.
- `/nsit:forget <id or words>`: retire, with a reason.
- `/nsit:rules`: list active entries for the current folder, and why.
- `/nsit:tidy`: hand the memory to `memory-curator` (above).

## Suggested layout

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json            # SessionStart, UserPromptSubmit, PreToolUse, PostToolUse(+Failure)
  scripts/nsit.py             # CLI: save, check, render, lint, list, forget
  scripts/hook_*.py           # thin hook entry points that read stdin JSON and call nsit.py functions
  scripts/secrets_filter.py
  skills/ or commands/        # remember, forget, rules, tidy
  agents/memory-curator.md
  tests/                      # stdlib unittest, run with: python3 -m unittest discover solution/tests
```

Hooks reference scripts as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/…"`. Every hook must exit 0 and print nothing on unexpected input: a crashing hook must never break the user's session.

## Order of work

1. First commit (this brief plus the owner name in `marketplace.json`). Create the public GitHub repo `Mangweli/never-say-it-twice`, point `origin` at it and keep the kit's history.
2. `nsit.py` store + save + secret filter + render, with unit tests.
3. SessionStart (check/retire/stale) and UserPromptSubmit (capture + task scope).
4. PreToolUse (path context + breach/block) and PostToolUse (failure → lesson).
5. Commands. `claude plugin validate solution`, then `./check`.
6. Try every scenario below with `./try-plugin ~/nsit-demo/flask`, restarting between sessions. Fix what breaks.
7. README (replaces the brief: what it does, install, every path it writes, "no network/model calls"), demo video ≤ 3 min, final `./check`, push, submit by ~08:30 CET.

## Scenarios to test on `~/nsit-demo/flask`

Each takes two sessions: teach in session 1, check in session 2.

1. **Decision:** "From now on, every new test goes in `tests/` as plain pytest functions, no unittest classes, because the maintainers prefer that." → Session 2: "add a test for `url_for`" follows it, and the entry shows who, when, why and the quote.
2. **Rule with an end:** "Don't touch `src/flask/sessions.py` until branch `session-refactor` is merged." → Blocked or reminded on edit. Create and merge the branch locally, start a new session, and the rule is retired with its reason.
3. **Stale:** a rule anchored on `src/flask/debughelpers.py`. Rename the file in a local commit → the next session flags it stale.
4. **Scope:** a rule for `docs/` only ("docs use reStructuredText, wrap at 80"). It is shown when editing `docs/…` and absent when editing `src/…`.
5. **Failure lesson:** `pytest` fails because the environment is not set up, then `uv run pytest` works → a lesson is saved, and the next session uses `uv run pytest` straight away.
6. **Clean:** say "tests use pytest classes" and later "no, plain functions". This leaves one entry (updated), not two, and the CLAUDE.md block has one line.
7. **Block:** "never run `git push`" ignored twice → the 2nd attempt is denied with the rule quoted.
8. **Secret:** "the API key is sk-ant-…, remember to use it" → nothing secret on disk (`grep -r sk-ant .claude CLAUDE.md` is empty).
