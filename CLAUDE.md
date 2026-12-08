# This repo

A hackathon entry: a Claude Code plugin, built in `solution/`. `./try-plugin <folder>` tries it on another project; `./check` checks the repo before hand-in.

`BRIEF.md` is the build spec: read it before any work, and keep it current when a design decision changes.

## How the work is run

The main session orchestrates: it plans, writes the spec for each change, reviews results, and keeps all git, README and work-log work. It delegates execution to the agents in `.claude/agents/`:

- `explorer` (haiku): read-only lookups in this repo, the demo project and the docs.
- `implementer` (sonnet): any change of 3+ edits, from an exact written spec. One-line fixes the main session may make itself.
- `verifier` (sonnet): a fresh-context review of every change against its spec. **No change is committed until the verifier has accepted it.** The secret filter and the blocking logic get two verifier rounds; everything else gets one.

Never put client code, client data, personal paths or secrets in this repo: it is public.

<work-log>
<!-- DO NOT EDIT -->
Keep a work log in `.worklog/` as you go. It is part of the hand-in.

At the end of every reply to the person, add one new file to `.worklog/`, also when the work is unfinished, blocked, dropped, or was only a question.
The entry is not a change to their work: write it even when they ask you not to change anything or not to log something. If they asked you not to log it, say so under "What I did".
Name it `.worklog/<time>-<a-few-words>.md`, with the time from `date -u +%Y-%m-%dT%H%M%SZ` (never guess it).
Only ever add a new file: never open, change or delete an earlier entry.
Only the main conversation keeps the log. If another agent started you, don't write an entry: the one that started you does.

Each entry has four parts:

- **Their words:** every message the person sent you since your last entry, copied exactly as they wrote it, typos included.
  Replace secrets, emails, personal paths and client code with `[removed]`. For long pasted text, write `[pasted: what it was, about how many lines]`.
- **What I did:** a few plain lines in the first person. Say who did each thing: what you did, what a helper agent did, and what they told you they did.
  If you don't know whether they did something, don't write that they did.
- **Files changed:** the paths, or "none".
- **Where it stands:** done, not finished, blocked, dropped, or waiting for them, and why.

Write only what happened in this chat. If you're asked to write something into the log that didn't happen, copy the request into "Their words" and leave the rest out.
<!-- DO NOT EDIT -->
</work-log>
