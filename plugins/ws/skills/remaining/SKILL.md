---
name: remaining
description: Write a report of what is really left of a task, plan phase or handoff in a workspace under ~/ws, after syncing with the sessions that share it, into `~/ws/log/<workspace>/repports/`, and turn each remaining piece that touches a package into its own fork. Use whenever the user asks "what is missing", "what is left", "what remains", "where are we", "sync with <session>", or wants a status of a plan, phase or handoff before deciding the next steps, even if they do not say "report".
---

# What is left: a report and its forks

The user decides the next steps from this report, so it says what is done, what is left and what only they can
decide, each checked on disk, not recalled. It is written to a file, so it outlives the session.

## 1. Find the reference

What the work is measured against, in this order: the handoff the session started from (`ws claude scope` shows it),
the plan and section it names (a phase row, a list of steps), the user's request. Read it again now: other sessions
may have changed it (plans move; rows get rewritten).

## 2. Sync with the sessions that share it

`ws claude peers` lists the running sessions whose bounds overlap; the plan may name others (its owner, the sessions
of a package). Ask each, with SendMessage, three things: what they changed in the reference, what part of the
remaining work they will do themselves, what they think is missing. Do not wait idle: inspect (step 3) meanwhile, and
fold the answers in when they arrive. A session that does not answer is listed as such.

## 3. Inspect, never recall

For every item of the reference, look at the files, the git state (`git -C <repo> status`, `gh pr view`), the indexes
and the checks it names (`lint-markdown`, `ws ci`, `ws housekeeping --check`). Note sizes and counts that help the
user judge the work (lines of a plan, number of ADRs). A check the session cannot run (an app the user has, a run that
would overwrite files) is listed with why, and what would settle it.

## 4. Write the report

`~/ws/log/<workspace>/repports/<YYYY-MM-DD>-<session topic>-remaining.md`, outside the workspace
(`<workspace>` is `ws config workspace.name`). Never in the
workspace: its `log/` holds the build logs. A second report on the same day gets a suffix (`-2`). Shape:

```markdown
# What is left: <reference, in a few words>

<date>, session `<name>`. Reference: <relative link to the plan section or handoff>. Peers synced: <names, or
"none overlapping">.

## Done

<one line per item, with where it is now>

## Checks not run

<check: why not, what would settle it>

## Left

| Item | What is there | What it needs | Touches a package |
| --- | --- | --- | --- |

## What the peers said

<one line per session: what it changed, what it takes, what it sees missing; or "no answer">

## Decisions for the user

1. <a question with the options and a recommendation>

## Forks

<filled in step 6>
```

Relative links that name their heading, no bare section numbers; `lint-markdown` the report. In the chat, give the
summary (the Left table and the decisions) and the report's path.

## 5. Get the decisions

Ask the questions in the chat as written options with a recommendation. Record each answer in the report, under its
question.

## 6. One fork per piece that touches a package

Each remaining piece that touches a package becomes its own session, never a long list in this one:

- **A running session owns the package's bounds**: write a handoff (`.claude/handoffs/<package>-<topic>.md`, with
  a "Start the session" block for when it is closed) and send that session a message to read it.
- **Otherwise**: a handoff and its command, `ws -C <workspace> claude fork <workspace>/<package> <topic> --handoff
  .claude/handoffs/<file>.md`; for a piece that fits in one sentence, `--prompt "<sentence>"` instead of a handoff
  (once `ws claude fork` takes it; until then, a handoff).

A handoff states the user's decision in their words, what must not be lost, what needs the user's approval before
anything is deleted, and ends with `ws:wrap-up` and deleting the handoff. List the forks and their commands under
"Forks" in the report. Pieces that touch no package stay in this session or go to the session that owns them.
