# Work is organized in tasks above forks, approved only at gates

Today each fork carries its own goal and bounds. Its peers come from overlapping bounds, its questions from its
brief, and its requests and handoffs from `.ws/agents/`. A piece of work that needs several forks has no home: its
goal is copied into each handoff, the forks find each other only when their bounds overlap, and the user answers
questions fork by fork, often the same decision twice. This record adds a **task**: one goal with acceptance
criteria, split into **subtasks** that forks do, and an **inbox** where the user approves the work at four **gates**
and nowhere else. Subtasks can appear while the task runs. Forks without a task keep working as today.

## Decisions

### D1: A task MUST be a document of the instance role `task`, at `tasks/<package>/<name>/`, with the mdquill kind `task`

The instance's `.ws/config` gains a role, read like `plan` and `report`:

```ini
[role "task"]
	path = tasks/<package>/<name>/
	kind = task
	shape = folder
	track = false
```

A task lives in the workspace that owns its main package, next to `plans/` and `issues/`, and the instance links
`tasks/` per workspace like `plans/` (a `[link "tasks"]` section, `each = workspace`). A task that spans packages
takes the package it mostly changes, or `<workspace>` for work on the workspace itself, as a plan does today. `ws
document write task <name> --package <p>` makes the folder and `task.md` from the kind's template, so the kind's
voice and parts hold. The kind `task` is a kind of the instance (`~/ws/.ws/mdquill/kinds/task/`), like `plan`.

**Rationale:** a task is something people read, approve and archive, like a plan: the role mechanism already places
documents, links them into the instance, indexes them and archives them (`archived/tasks/...`). ADR 0002 puts a
tool's own data in `.ws/<tool>/` (a tool's kinds, its config, things nobody reads), so it does not fit: a task in
`.ws/tasks/` would be hidden from the window's file tree, left out of `doc-links`, and outside the archive rules. The
`.ws/agents/` files (requests, briefs, handoffs) are short-lived messages between sessions; a task lasts weeks.

### D2: A task folder MUST hold one file per subtask, decision, inbox item and review, and every file MUST have exactly one writer

```text
tasks/<package>/<name>/
  task.md              the user's: goal, acceptance criteria, gates, status (D3)
  plan.md              the lead's: how the work is split, in what order (kind plan)
  contracts/<name>.md  the user's once frozen at G2: interfaces several subtasks share
  subtasks/s<N>.md     one per subtask (D4)
  decisions/d<N>.md    one per decision the lead took alone (reversible, inside one package)
  inbox/i<N>.md        one per item waiting for the user (D5)
  reviews/r<N>.md      one per reviewer report (kind review), attached to an inbox item
```

| File | Writer | Through |
| --- | --- | --- |
| `task.md` | the user | `ws task new`, `ws task close`, `ws task inbox approve` of a gate item, or the user's editor |
| `plan.md`, `decisions/` | the lead session | its own edits; `ws task decision add` makes the file |
| `contracts/` | the session that drafts it, until G2; then the user only | its edits; G2's approval freezes it |
| `subtasks/s<N>.md` | its front matter: `ws task` only; its "Handoff notes" section: the owning fork | `ws task subtask ...`; the fork's edits |
| `inbox/i<N>.md` | `ws task` only | `ws task inbox ...`, `ws task subtask propose` |
| `reviews/r<N>.md` | the reviewer | its report |

Numbers are given by creating the file with `O_EXCL` (`s1`, `s2`...; a taken number moves to the next), so two
forks proposing at once get two files. Every `ws task` write is a temporary file renamed over the target, under a
lock on the task folder (`.lock`), the way `ws claude brief` writes a brief.

**Rationale:** with one file per item, two forks never edit the same file, so their commits never conflict when the
workspace's repository is merged, and a reader sees an item's history in its own `git log`. One writer per file (and
per part, for a subtask's front matter and its notes) means a file is never half-written by two processes, and the
writer of a wrong value is known.

### D3: `task.md` MUST carry the goal, the acceptance criteria, the four gates and the status in its front matter

```yaml
---
kind: task
name: bridge-v2
package: robots-sim
goal: Expose the DVL, IMU and thrusters to the framework with under 5 ms added latency.
lead: robots-sim:bridge-v2-lead          # the lead session's name; empty until one is forked
status: active                          # spec | active | merging | done | closed
acceptance:
  - {id: a1, text: DVL, IMU and thrusters reach the framework}
  - {id: a2, text: Added latency under 5 ms at p99, measured at G3}
gates:
  G0: {name: spec, status: approved, item: i1, at: 2026-12-07T10:00:00Z}
  G1: {name: decomposition, status: open, item: i4}
  G2: {name: contracts, status: pending}
  G3: {name: integration, status: pending}
created: 2026-12-07T09:40:00Z
---
```

The body says the goal at length and what is out of scope. A gate's `status` is `pending` (no item yet), `open` (an
inbox item waits), `approved`, or `changes` (the user asked for changes; a new item reopens it). The task's
`status` is `spec` until G0 is approved, `active` until G3 is, then `merging` while a subtask's PR is open, then `done`;
`ws task close` sets `closed` for a task dropped before. A gate is approved only through its inbox item.

- **G0, spec:** the user's `task.md` and its acceptance criteria, before any fork works on it.
- **G1, decomposition:** `plan.md` and the subtasks it proposes; approving it makes them `active`.
- **G2, contracts:** the files in `contracts/`; once approved they are frozen, and a change to one is a new `contract`
  item.
- **G3, integration:** the result against every acceptance criterion, with the reviewer's report.

**Rationale:** the user approves at four points they choose to look at, not at every question a fork has. The
criteria get ids so a reviewer's report and an inbox item can tick them one by one.

### D4: A subtask MUST record its id, parent, owning fork, bounds, status, why it was spawned and its handoff notes

```yaml
---
kind: subtask
id: s5
title: Add a DVL message type
parent: s1                          # another subtask, or empty for one of the task's own
fork: robots-sim/bridge:s1-ros-adapter   # the owning fork's name; empty until forked
paths: [src/bridge_interfaces/**, src/bridge/**]
status: proposed                    # proposed | active | done | parked
why: touches the frozen contract Dvl.idl     # why it was spawned
proposed_by: robots-sim/bridge:s1-ros-adapter
item: i7                            # the inbox item that decides it, while one does
created: 2026-12-07T16:51:00Z
---

## Handoff notes

<!-- The owning fork's: what is done, what is left, where to look. -->
```

A subtask is `proposed` until approved (by G1 for those `plan.md` starts with, or by its own `subtask-proposal` item
or the lead for one that appears later; see the lead's triage below), `active` once approved, `done` when its fork
says so (`ws task subtask done`, refused while a PR it records in `prs` is open), and `parked` when set aside. Its bounds become the owning fork's bounds when it is
forked.

**Rationale:** `parent` and `why` give the user the tree of how the work grew, which the window draws; `fork` links a
subtask to the session that does it, so its live state and activity can be shown; the notes let the next fork, or the
lead, take over without reading a transcript.

### D5: An inbox item MUST follow one schema, and it MUST replace a brief's questions for task work

```yaml
---
kind: inbox
id: i7
task: robots-sim/bridge-v2
type: contract                       # gate | contract | subtask-proposal | decision-batch | criterion | approval
gate: G2                             # for a gate item only
title: Add a DVL message type
from: robots-sim/bridge:s1-ros-adapter    # the session that raised it
blocks: [s1]                         # subtask ids, gate ids, or `all`
refs: [s5]                           # what it decides: subtasks, decisions, contracts
evidence: [reviews/r3.md, contracts/Dvl.idl]   # paths relative to the task folder or the workspace
status: open                         # open | approved | changes | parked
note: ""                             # the user's note; required for changes
created: 2026-12-07T16:51:00Z
answered: null
supersedes: null                     # the item it replaces after a `changes`
---

What the item asks, in a few lines.
```

The field the request called `kind` is `type` here, because `kind` is mdquill's field for the document's kind in
every front matter of the instance. An item is answered once; a `changes` answer is followed by a new item that
`supersedes` it. A decision batch lists the decisions it covers in `refs`; the user may veto some of them when
approving the batch (D6), which marks those decisions `vetoed`.

A task fork asks the user nothing outside the inbox. The lead asks the user only through the inbox:
`ws task inbox add <task> --type <gate|contract|decision-batch|criterion> ...`; a question outside a gate becomes a
decision (`ws task decision add`) that goes in one `decision-batch`. A worker never asks the user: it sends the
question to the lead (SendMessage), who answers it or puts it in the inbox. A task fork's brief keeps `done` and
`next` only: `ws claude brief ask`, `--side` included, is refused there with the command to use instead, and so is
AskUserQuestion; a turn that ends on a question in the reply is stopped once and told where the question goes.

**Rationale:** briefs are per session, so a decision that touches three forks was asked three times, and answered
differently once (2026-10-14, the reason for the rule "one decision, one place"). One queue across tasks, sorted by
what each item blocks, is what the user asked to approve from. A brief that only showed the inbox would keep two
places that can each hold a question; replacing them for task work leaves one.

### D6: `ws task` MUST be the only writer of task files other than the documents' text, and every read command MUST take `--json`

```text
ws task new <name> --package <p> --goal "<line>" [--accept "<criterion>"]...   writes task.md, status spec
ws task list [--all] [--json]                    the workspace's tasks (with --all, every workspace's)
ws task show <task> [--json]                     task.md, plan, subtasks, decisions, inbox, reviews, forks
ws task close <task> [--reason "<why>"]          status closed (done comes after G3)
ws task subtask propose <task> --title "<t>" --why "<w>" [--parent s<N>] [--paths <glob>...]
                                                  writes s<N> proposed, and a subtask-proposal item
ws task subtask approve|park <task> <s<N>> [--note "<n>"]   the lead's or the user's direct answer
ws task subtask done <task> <s<N>>               the owning fork, when its work is merged or handed back
ws task decision add <task> --title "<t>" [--subtask s<N>]  the lead's reversible decision, d<N>
ws task inbox add <task> --type <type> --title "<t>" [--gate G<N>] [--blocks <id>...] [--refs <id>...]
                  [--evidence <path>...] [--supersedes i<N>]
ws task inbox list [--all] [--json]              open items of every task, sorted by what they block
ws task inbox diff <task> <i<N>> [--json]       the item's range as hunks (D10)
ws task inbox approve <task> <i<N>> [--note "<n>"] [--veto d<N>]... [--comment "<file>:<n>=<text>"]...
ws task inbox changes <task> <i<N>> --note "<n>" | --comment "<file>:<n>=<text>"...
ws task inbox park <task> <i<N>> [--note "<n>"] [--comment ...]...
ws task ask <task> <i<N>> [--line <file>:<n> | --file <file>] "<question>"   a read-only question (D10)
ws task asks <task> [<i<N>>] [--json]
ws claude fork <entrypoint> <topic> --task <task> [--subtask s<N>] [--lead]
```

`<task>` is `<package>/<name>`, or `<name>` alone when it is unique in the workspace; `-C <workspace>` reaches
another workspace. Approving a gate item sets the gate `approved` in `task.md` (G0 sets the status `active`, G3
`merging` or `done`); approving a `subtask-proposal` or G1 makes its subtasks `active`. `approve`, `changes` and `park` each also
send a request to the task's lead (`ws claude request <lead> ...`): through its ws inbox when it runs, otherwise as a
request file it reads at its next start. A fork with `--task` gets the subtask's bounds and `task` and `subtask` in
its `sessions.json` entry; `--lead` makes it the task's `lead`. `inbox list` sorts gates first (G0 to G3), then by
the number of active subtasks an item blocks, then oldest first. The `--json` shapes are part of this record: the
package's `doc/claude-code.md` lists them, and the window's Tasks view reads nothing else.

**Rationale:** the WS Sessions window, the hooks and the sessions all call the same commands, so a write is checked
the same way whoever makes it, and the window never writes a file. A subcommand per action, like `ws claude
request --done`, keeps each write small enough to test alone. `inbox add`, `subtask done` and `decision add` were not
in the request; without them a lead could open a gate or record a decision only by writing the file by hand.

**Amendment (2026-12-14):** the first tasks run showed three writes missing from the list, each done by hand or not
at all. They join it, with the same rules (one writer, `--json`):

```text
ws task criterion add <task> "<text>" [--item i<N>]          the user's: a new criterion, the next a<N>
ws task criterion set <task> <a<N>> "<text>" [--item i<N>]   the user's: a criterion's new text
ws task criterion drop <task> <a<N>> [--item i<N>]           the user's: kept in task.md as dropped, never reused
ws task subtask assign <task> <s<N>> --fork <session>        the lead's or the user's: the fork owning the subtask
ws task review prepare <task> <s<N>> --range <repo>@<base>..<head> | --clean   the reviewer's worktree at the head
```

The criteria stay the user's (D3): a fork on the task, the lead included, is refused and proposes a change with an
inbox item of the new type `criterion`, which `--item` approves as the change is applied. `assign` lets a fork own
several subtasks, so the subtask whose work another fork did has an owner to write its notes. An item answered
`changes` keeps that status and gets `superseded_by` once a new item of the same type names it with `--supersedes`
(D5); until then `ws task inbox list` lists it after the open items, `with_lead` in its JSON, and a gate answered
`changes` takes its next item only that way.

**Amendment (2026-12-20):** G3 made a task `done`, and a fork its subtask, with their PRs still open, so finished work
could still change or never land. Both now wait for the merge, with two more commands:

```text
ws task subtask pr <task> <s<N>> <pr>...   the owning fork's: the PRs the subtask waits for, kept in its `prs`
ws task prs <task>                         reads them with gh; a merging task with none open is done
```

A command moves the task from `merging` to `done`, not `show`: a read writes nothing, and the window polls `show
--json`, which would call GitHub at every poll. A PR closed without a merge does not hold the task, or a dropped one
would hold it forever. Nothing watches GitHub, so a merge is noticed at the next command that reads it; while the
task is `merging`, the stop hook of the lead and of each active fork runs `ws task prs` at every stop.

Once a fork's subtask is done, or the lead's task, its stop hook checks nothing more and blocks one stop to ask for the
skill `ws:wrap-up`; the session then says it is finished and waits for the user to close it, never ending itself. A
done subtask's tests are not run again: its worktree may be gone once its PR is merged, and its test could only
fail.

### D7: Peers MUST be computed within the task first, then from overlapping bounds as today

A session with a task lists, before its other peers, every running fork of the same task, overlap or not, with its
subtask's id, title and status. Then come the peers by overlapping bounds, as today, without repeating those already
listed. A session without a task sees no change.

**Rationale:** forks of one task must coordinate even when their bounds do not touch (the adapter and the endpoint of
a bridge), and their link is known, not guessed from globs.

### D8: Forks without a task MUST keep working unchanged

Nothing is migrated. A fork without `--task` has no `task` in its `sessions.json` entry, its brief keeps its
questions, and its peers come from bounds. `WS_TASK` and `WS_SUBTASK` are set only for a fork with a task. The
handoff `ws-tasks` (tasks in stages under `~/ws/tasks/`, 2026-10-08) is archived as replaced by this record: its
review stage becomes the reviewer at G3.

**Rationale:** about thirty sessions are open across four workspaces; none needs to move for the task layer to work,
and a task can be tried on one piece of work first.

### D9: A fork with a task MUST get `WS_TASK` and `WS_SUBTASK` in its environment, and every metrics event MUST carry them

The `SessionStart` hook writes `WS_TASK=<package>/<name>` and `WS_SUBTASK=s<N>` (empty for the lead) into
`$CLAUDE_ENV_FILE`, from the fork's `sessions.json` entry, and adds to the session's context `task.md`, its subtask
file and the open inbox items that name it in `blocks` or `refs`, or that it raised. The `claude-metrics` hook adds
`task` and `subtask` to every event it records when they are set.

**Rationale:** the window shows each subtask's live activity from the metrics events; without the task in each event
it would have to join every event to `sessions.json`. The environment file is the way Claude Code gives a variable
to every later command of the session.

### D10: The review page's asks MUST stay apart from the review

The window's review page shows an item's diff (`ws task inbox diff`) and offers two things on every line: a
**review comment** and a read-only **ask**. A comment goes to the lead, and through it the worker, only with the
user's answer (`approve`, `changes` or `park --comment "<file>:<n>=<text>"`), kept in the item's front matter and
listed in the request as `<file>:<n>: <text>`. An ask goes to the **explainer**, a subagent `ws:explainer` with the
tools Read, Grep and Glob only, and its answer stays in `inbox/<item>/asks/a<N>.md`:

```yaml
---
kind: ask
id: a2
task: renderer/lidar-bridge
item: i7
file: driver/points.cpp                # null for the whole item
line: 55                               # null for a whole file
side: new                              # old for a removed line
question: Why is the covariance copied without its frame?
status: answered                       # pending | answered | failed
error: null
created: 2026-12-08T10:00:00Z
answered: 2026-12-08T10:00:21Z
---
## Answer

Line 55 copies ...; the frame is set at line 61 (driver/points.cpp:61).
```

Nothing of an ask reaches the lead or a worker: `ws task ask` sends no request, `ws task ask|asks` refuse a fork on
the task, `show` and `inbox list` give a fork its items without their asks, its start context holds none, and the
guard refuses its Read, Grep and Glob of `asks/` and its shell commands naming them. The explainer gets the diff
range, the hunk around the line, `task.md`, the subtask files the item refers to and `contracts/`, never a
transcript, a handoff or another ask, and a hook refuses it every other tool. When the user turns an ask into a
comment (`--from-ask <comment n>=a<N>`), the request quotes the ask's question, the user's own words, never its
answer. An ask's `repeats` lists the same question asked on the task's other items.

**Rationale:** a question is not a request for a change. If the lead saw the user's questions, it would read each
as a hint of what to fix and act on it, and the worker would get a change nobody asked for; if it saw the
explainer's answers, a model's reading of the code would steer the work as if the user had said it. What reaches
the lead is only what the user chose to send, in their own words. The explainer only reads and cites, so an answer
can be checked line by line, and it is not the reviewer: it does not judge the diff against the criteria. A question
asked on several reviews is a gap in the handoff or the docs, which `repeats` shows.

## Considered options

- **`.ws/tasks/<name>/`, by ADR 0002:** a task in the tool's data folder; set aside because tasks are documents people
  read and approve, and the role mechanism already places, links, checks and archives documents (D1).
- **`~/ws/tasks/<id>/` across workspaces** (the handoff `ws-tasks`): one folder for every workspace; set aside
  because a task's subtasks, plans and contracts belong to a package, which lives in one workspace, and the instance
  already links each workspace's documents.
- **One `task.json` per task:** every subtask and inbox item in one file; set aside because parallel forks would
  write the same file, and a merge of the workspace's repository would conflict.
- **Briefs as a view onto the inbox:** keep brief questions, and show inbox items in the brief form too; set aside
  because two places to ask would stay, and the same decision could be asked in both (D5).
- **Asks answered by the lead:** the review page's questions sent to the lead, which knows the plan; set aside
  because the lead would take each question for a change to make, and the user's questions would steer the work
  without being a decision (D10).
- **Subagents as workers:** the lead spawns its workers as subagents; set aside because a subagent cannot spawn
  another one, cannot be resumed by the user, and has no terminal of its own: workers stay forks.

## Consequences

- **New:** the role `task` and the kinds `task`, `subtask`, `inbox` and `review` in the instance; `ws task`; `--task`,
  `--subtask` and `--lead` on `ws claude fork`; `task` and `subtask` in `sessions.json` and `list --json`.
- **Changed:** `ws claude brief ask` and AskUserQuestion are refused in a fork with a task, and its stop hook blocks
  once a turn that ends on a question; the peers hook
  lists task peers first; the `claude-metrics` hook records `task` and `subtask`.
- **The window** gets a Tasks view next to the sessions view (in the WS Sessions extension), reading only the
  `--json` commands and writing only through `ws task`.
- **The lead and the reviewer** (a skill `ws:lead`, a subagent `reviewer`, the write-ownership and stop hooks) come
  after this record, in their own changes.
- **The review page** (D10): `ws task inbox diff`, comments on the answers, `ws task ask|asks`, the subagent
  `explainer` and its hook `explainer-guard.py`; the guard also refuses a task fork any reading of the asks.
- **Harder:** a task is one more kind of document to keep; `ws housekeeping` must check that every subtask's `fork`
  exists and every open item's `refs` resolve.

## References

- [ADR 0002](0002-tool-data-in-ws-folder.md), where a tool keeps its data inside a workspace.
- The package's [doc/claude-code.md](../claude-code.md), sections "Sessions running alongside", "Requests between
  sessions" and "The brief", which describe what a task is added on top of.
