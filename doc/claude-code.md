# Claude Code in the workspaces

How Claude Code is set up for the workspaces under `~/ws`: where its knowledge lives, how sessions are organized, the
`ws claude` command that manages them, and the plugins and hooks every workspace shares. This page is for people; what
Claude reads is listed in [Where knowledge lives](#where-knowledge-lives). Each workspace's own `.claude/README.md`
adds what is specific to it.

## Contents

- [The idea](#the-idea)
- [Where knowledge lives](#where-knowledge-lives)
- [Sessions: entrypoints and forks](#sessions-entrypoints-and-forks)
  - [Sessions running alongside](#sessions-running-alongside)
  - [Requests between sessions](#requests-between-sessions)
  - [The brief](#the-brief)
  - [Tasks](#tasks)
    - [The lead, the reviewer and the hooks](#the-lead-the-reviewer-and-the-hooks)
- [Daily workflow](#daily-workflow)
- [The ws claude command](#the-ws-claude-command)
- [Adding a package](#adding-a-package)
- [Keeping knowledge up to date](#keeping-knowledge-up-to-date)
- [What Claude Code can read from .claude](#what-claude-code-can-read-from-claude)
  - [The ws plugins](#the-ws-plugins)
  - [Hooks](#hooks)
- [For tools: the JSON list, requests and handoffs](#for-tools-the-json-list-requests-and-handoffs)
  - [Tasks as JSON](#tasks-as-json)
- [Files](#files)

## The idea

A Claude Code session forgets everything when it ends, and a long session gets slower and more expensive as its
conversation grows. So:

- **Knowledge lives in files**, not in conversations. Files are always current, versionable and readable by people.
- **Sessions are short and disposable.** Each task (a feature, a bug, a review) gets its own session, forked from a
  prepared starting point, and is deleted when it goes stale.
- **Every session starts in a workspace root** (the folder holding `.ws/config`), including work on this package,
  which is done from the workspace that holds it, like any other package. Claude Code keys memory by the folder a session starts in, so every session of a workspace shares that workspace's
  memory.

## Where knowledge lives

```mermaid
flowchart LR
  subgraph always["Loaded when any session starts"]
    claudemd["CLAUDE.md<br/>workspace layout, conventions, sessions"]
    memory["memory/MEMORY.md<br/>index of the user's preferences"]
  end
  subgraph ondemand["Loaded when needed"]
    rules[".claude/rules/&lt;package&gt;.md<br/>package context"]
    skills["~/ws/.claude/plugins/*/skills/<br/>procedures"]
    memfiles["memory/*.md<br/>one preference each"]
    docs["plans/, repports/, issues/, docs/<br/>full documents"]
  end
  session(("session"))
  claudemd --> session
  memory --> session
  rules -->|"a file of the package is read"| session
  skills -->|"the task matches a skill"| session
  memfiles -->|"the index entry looks relevant"| session
  docs -->|"Claude follows a link"| session
```

| What | Where | Loaded | Holds |
| --- | --- | --- | --- |
| Workspace instructions | `<workspace>/CLAUDE.md` | Every session, at start | Layout, build, conventions, how sessions work |
| Package context | `<workspace>/.claude/rules/<package>.md` | As soon as the session reads a file of that package (`paths:` in the file's header) | Fixed facts, architecture map, pitfalls, where to look. Not branch, PR or commit state: git and `gh` have it |
| Workspace-wide rules | `<workspace>/.claude/rules/*.md` without a package (for example `autoproj.md`) | When a matching file is read | Conventions and where things are |
| Procedures | `~/ws/.claude/plugins/<plugin>/skills/<name>/SKILL.md` | When the task matches the skill's description | See [The ws plugins](#the-ws-plugins) |
| Memory | `~/.claude/projects/<start folder>/memory/` (for `/home/me/ws/robots/robots-sim`: `-home-me-ws-robots-robots-sim`) | `MEMORY.md` (the index) at start; each entry when relevant | The user's preferences and corrections, written by Claude when told |
| Documents | `<workspace>/plans/`, `repports/`, `issues/`, `docs/` | When Claude reads them | Everything long; the files above point to them |

These loading rules were measured with headless sessions (2026-10-05). A rule with `paths:` loads the moment
the session reads a matching file, so package context costs nothing in a session that does not touch the package, and
is always the current version of the file. A `HANDOFF.md` that nothing imports is never loaded.

Memory is not stored per session. It is stored per starting folder, which is why sessions must not be started from
`src/<package>`: they would get a different, empty memory. Each workspace has its own; preferences that hold
everywhere belong in `~/.claude/rules/`, loaded by every session of every project.

## Sessions: entrypoints and forks

```mermaid
flowchart TD
  ws["robots-sim<br/>workspace entrypoint"]
  tvw["robots-sim/renderer<br/>package entrypoint"]
  rlp["robots-sim/sonar-view<br/>package entrypoint"]
  f1["robots-sim/renderer:shape-setters<br/>fork"]
  f2["robots-sim/sonar-view:driver-monitor<br/>fork"]
  f3["robots-sim:autoproj-cleanup<br/>fork"]
  tvw --> f1
  rlp --> f2
  ws --> f3
```

Names follow Docker's: `<workspace>[/<package>][:<topic>]`, the workspace from `workspace.name` in its `.ws/config`.
`ws claude rename` renames a session; `ws claude relocate --rename-sessions` maps the names of an older scheme.

- An **entrypoint** is a session made once by `ws claude entrypoint add` and never worked in: it is only forked.
  The workspace entrypoint knows the workspace (it read the workspace's `.claude/README.md`); a package entrypoint also
  read the package's README, which loaded the package's rules.
- A **fork** is a new session that starts with a copy of an entrypoint's conversation. It is where work happens.
- Entrypoints are cheap to rebuild (`ws claude refresh <entrypoint>...`), because what they know comes from files.
- The setup prompt of an entrypoint says that any message after its reply comes from a fork. Without that, a fork
  reads "you are the entrypoint, never worked in" in its own history and refuses to work (seen in headless tests,
  2026-10-05).
- What a fork inherits from its entrypoint's setup stays frozen: the setup prompt, the files the setup read on purpose
  and the summary it replied with. `CLAUDE.md` and memory are loaded again when the fork starts, and a rule in its
  current version once the fork reads a matching file. When a task makes a frozen part
  wrong, the fork records a **refresh request** on exit (`ws claude refresh --request "<why>"`, step 4 of
  `ws:wrap-up`). Until the entrypoint is refreshed, `ws claude list` marks it "needs refresh", `ws claude fork`
  shows the requests and offers to refresh first, and a `SessionStart` hook (`ws claude refresh --hook`) tells each
  fork started from it what is out of date.
- **Sessions stay on the machine.** A session's transcript and the project's memory live in `~/.claude/projects/`,
  outside the workspace's repository, and `.claude/sessions.json` (which names them) is not tracked. A clone of the
  workspace on another machine (`ws bootstrap <url>`) has its documents and rules, none of its sessions: there,
  `ws claude refresh` makes the entrypoints again from the workspace's files, and `ws claude resume` finds nothing.

### Sessions running alongside

Several forks often run at once, all started in the workspace root. Each fork has a **goal** (one line: what it is
for) and **bounds** (the paths it works in, as globs). By default a fork gets its entrypoint's bounds: the whole
workspace (`**`) for the workspace entrypoint, the `paths:` of the package's rule for a package entrypoint. Declare
them when forking (`--goal`, `--paths`, or `--handoff <file>`, which takes the goal and bounds its frontmatter gives,
else the goal from its title, and sends "Read <file> and follow it" as the first message), or later from inside the
session with `ws claude scope`.

Two sessions are **peers** when both run and their bounds overlap (one glob's fixed prefix contains the other's, so
a workspace fork is a peer of every fork). They can be in any two workspaces `ws ls` finds, whatever their groups:
the bounds alone decide. Bounds are compared as written and also with their fixed prefix resolved through links,
so a bound written through a link (`~/ws/doc/**`, a link into a package) and one written to the folder it points to
name the same files. The prefix is resolved as far as it exists on disk (`~/ws/doc/new/**` becomes
`<package>/doc/new/**`), and a link below a glob is not followed: the instance's `**` does not reach the package
through `~/ws/doc`. A link of a workspace into one nested in it stays the outer one's file, so a fork bound to
`doc/**` and a fork with `**` of the same workspace are peers. A workspace nested in another (every
workspace sits in the instance `~/ws`) belongs to itself: the outer one's bounds, `**` included, leave its files
out, so a session of the instance and a session of a workspace in it are peers only when one names a file inside the
other. A `SessionStart` hook of the `ws` plugin (`ws claude peers --hook`) tells a
starting or resumed session its own goal and bounds and lists its peers: name, state, bounds and goal (or, for a peer
with no declared goal, its first request). The same hook on `UserPromptSubmit` speaks again only when the peers
change. A session is asked to stay out of its peers' bounds and to tell them (`SendMessage`) or the user when it must
step in.

Bounds are meant to be semantic: the files that affect the goal (those the session edits, and those whose change by
another session would invalidate its work). A fork derives them itself once it knows its task: while its goal or
bounds are still inherited, the hook reminds it on every prompt to run `ws claude scope --goal ... --paths ...`.
Work across workspaces starts in the workspace it mostly changes and declares the others' paths in its bounds as
absolute globs.

A fork whose goal is reached marks itself **done**: `ws claude scope --done` (the last step of `ws:wrap-up`) writes
`status: done` and the date on the fork in `sessions.json`, and archives the handoff it was started from, if any
(`archived/.claude/handoffs/`, with a row in `archived/README.md`, and its row in mdquill's table of documents moved
along, as `ws document mv` does). A done session holds no files, so it is no one's peer; on each prompt the hook tells
it its goal is done. The user then gives it a new goal (`ws claude scope --goal ...`, which clears the done state) or
closes it, and `ws claude prune --done` removes the done forks once they have exited. Entrypoints are never done.

### Requests between sessions

A **request** is one session, or a tool, asking for work that another session will do. A message sent with
`SendMessage` reaches only a Claude session that runs, and only from another one; a request is a file, so any tool can
write one, and nothing is lost when the peer is closed. A new session asked from inside a session is a handoff
instead.

- **A request for an existing session:** `ws claude request <session> "<text>"` writes
  `<workspace>/.ws/agents/requests/<session>/<id>.md`. When the session next starts or is resumed, a `SessionStart`
  hook of the `ws` plugin (`ws claude request --hook`) adds the request to its context and marks it taken. The session
  tells the user what it asks, proposes the work, starts once the user agrees, and closes it: `ws claude request
  --done <id>` at the end, `--decline <id> --reason "<why>"` if it will not be done. Chosen because nothing runs
  without the user, and it works with no editor or window open. A request for a running session reaches it at once
  through its inbox (below); one for a running session without a live inbox is refused, and one for an entrypoint too,
  since entrypoints are never worked in. A fork on a task ([Tasks](#tasks)) is told otherwise, here and by its inbox:
  it does what falls within its task without asking in its session; for what needs the user's yes, the lead opens an
  item in the task's inbox, and a worker asks its lead. A fork whose
  goal is done still gets its requests, and decides with the user: it takes one by giving itself a new goal, or
  declines it with the reason the hook hands it, which tells the asker to ask a new fork through a handoff (`ws claude
  fork <entrypoint> <topic> --prompt`). An open request (pending or taken) is kept until it is answered, whatever its
  age. A request left taken when its session ends stays taken, and is given again at the next start.
- **A new session:** `ws claude fork` run from inside a Claude Code session (Claude Code sets
  `CLAUDE_CODE_SESSION_ID`) does not start Claude: a session cannot open an interactive Claude Code in its own place.
  It writes a handoff for the fork where the instance's handoff role says (`role.handoff.path`,
  `.ws/agents/handoffs/<package>-<topic>.md`; `<topic>.md` for the workspace's own entrypoint), with the fork's name,
  entrypoint, topic, goal and bounds in its frontmatter, or adds them to the one given with `--handoff` (keeping the
  goal and bounds it already has unless `--goal` or `--paths` is given, so a handoff reused after a decline carries
  those its last fork was given); it prints the
  command that starts it and records nothing else. A window offers the handoff as soon as it is written, so it is
  whole then: the brief comes in the same call, with `--prompt` (`--prompt -` reads it from stdin) or in a file
  written first and passed with `--handoff`, and a fork asked with neither is refused. The handoff is never filled in
  afterwards: a session started from it at once would read only its title. The user runs the command, or a tool that
  watches the handoffs (an editor window) offers to: `ws claude handoff --list` shows them, `--take`, `--back` and
  `--decline` change their state, and `fork --handoff` marks one started. `--start` starts Claude anyway; entrypoint
  setups (`WS_SETUP`) are not affected.
- **A running session: the ws inbox.** `ws claude fork` and `resume` start each session with an inbox, a channel of
  Claude Code: an MCP server, `ws claude inbox <session-id>`, that pushes into the running session each pending request
  left for it, before or after it started, marked taken, in the words the start hook uses. The inbox and the start hook
  both look at the pending requests, and a request goes to the one that moves it from pending to taken, so it is shown
  once; the start hook shows again the requests taken before the session's process started (a reminder at a resume), not
  those the inbox took in this run. A push that does not go out puts the request back to pending. The inbox looks every
  second (`WS_INBOX_POLL`, in seconds); the session reads a request between two tool calls, or wakes up for it when
  idle, 2 to 3 s after it is written in the trial; a tool call is never interrupted. A pass that fails (`sessions.json`
  read while written) is reported on the server's stderr and the next one goes on. While it runs, the inbox keeps its
  pid in `.ws/agents/requests/.inboxes/<session-id>`: `ws claude request` accepts a running session only when that
  process is alive and started by the session's Claude Code, so a declined warning or an inbox that failed or ended
  counts as none. With the plugin `ws-inbox@ws` allowed ([The inbox without its question](#the-inbox-without-its-question)),
  the server is the plugin's; else it comes on the command line (`--mcp-config` with the JSON itself, so no workspace holds a
  `.mcp.json`), with `--dangerously-load-development-channels server:ws-inbox`: while channels are a research preview, a
  channel that is not on Claude Code's allowlist needs it, and Claude Code shows a full-screen warning at every start,
  resumes included, until someone confirms it (Enter, its default answer). `ws` sets `MCP_PROTOCOL_NEGOTIATION=legacy`
  for the session too, since Claude Code's newer MCP handshake registers no channel. A session started before, or by
  hand, has no inbox: its requests wait for its next start, as above. `claude.channel = false` in a workspace's
  `.ws/config` starts its sessions without the inbox (`list --json` says it, `channel`). The session's screen also shows
  `server:ws-inbox · no MCP server configured with that name` at start: Claude Code checks the name before the servers
  of `--mcp-config` are loaded, and the inbox works all the same (Claude Code 2.1.303). Chosen over handing requests
  over at the next prompt, which never wakes an idle session, and over a window typing into a terminal, which reaches
  only the window's own sessions.
- **`--now`:** marks a request as urgent: a tool that watches the requests resumes the session at once instead of
  waiting for the user to. Without such a tool, it waits like any other.

`ws claude request --list` shows the open requests (pending or taken). Requests done or declined are deleted when a
new one is written, once they were closed longer ago than Claude Code keeps transcripts (`cleanupPeriodDays`, 30 days
by default, read from the workspace's `.claude/settings.local.json`, its `settings.json`, then the user's): a request
lives as long as the sessions it names. A workspace can keep them for less, never more, with
`claude.requests-kept-days` in its `.ws/config`. A renamed session's requests move with it. These are not the
refresh requests of entrypoints (`ws claude refresh --request`), which live in `sessions.json`.

#### The inbox without its question

Claude Code asks to confirm "Loading development channels" at each start of a session with an inbox, and has no flag
or user setting that skips it (2.1.353). It loads a channel with no question only from a plugin on its allowlist, which
only Claude Code's managed settings, a file root writes, can extend. So the inbox is also the plugin `ws-inbox@ws`,
and whoever wants no question allows it once per machine; `ws bootstrap` prints the steps left and never takes them:

```sh
claude plugin install ws-inbox@ws --scope user
sudo mkdir -p /etc/claude-code
echo '{"channelsEnabled": true, "allowedChannelPlugins": [{"marketplace": "ws", "plugin": "ws-inbox"}]}' |
  sudo tee /etc/claude-code/managed-settings.json
```

- **What the file does besides:** it is policy for every Claude Code session of the machine, and
  `allowedChannelPlugins` replaces Anthropic's own list of channel plugins, so any of those in use must be added to
  it. When the file exists already, add the two keys to it instead of writing over it.
- **What `ws` does:** with the plugin listed there and enabled (in the user's settings or the workspace's),
  `ws claude fork` and `resume` pass `--channels plugin:ws-inbox@ws`; with either missing, the flag and its question,
  as before.
- **Whose inbox it is:** Claude Code starts the plugin's server in every session that has it. `ws` names the session
  and its own process, which becomes Claude Code, in the environment (`WS_INBOX_SESSION`, `WS_INBOX_ROOT`,
  `WS_INBOX_CLAUDE`), and the server runs the inbox only when that process started it. A Claude Code started inside the
  session inherits the environment but is another process: its server idles, and takes no request.

### The brief

A session's **brief** says where its goal stands (what is done, what is next) and the questions it waits on, so a
tool such as an editor window can show them with a form to answer, instead of the user reading the whole reply. The
session keeps it with `ws claude brief`, never by editing the file: the command keeps the questions from one call to
the next, so the brief stays whole, and checks every write against the format.

- **What a session is told:** the `SessionStart` hook (`ws claude peers --hook`) adds the instructions to every
  session of a workspace, about a dozen lines: at the end of a turn that moved its goal, `set --done --next`; every
  question its reply asks the user, `ask` (with options, a recommendation, a link, `--side` for one off the goal);
  a side turn leaves done and next as they are; no Claude Code question tool, whose answer must be typed in the
  terminal. A task fork's notice has no `ask` line: it asks only as [Tasks](#tasks) says. The goal is the session's `ws claude scope --goal`, never written twice.
- **What the user's answers do:** a tool records them in the brief (`answer`), types them into the session as one
  prompt, `Answers to your brief of <time>:` then `<id>: <answer>`, and marks them `delivered`; the session's next
  `set` clears the questions delivered. Answers kept in the brief are never lost: `show` lists them.
- **A renamed session keeps it:** `ws claude rename` moves the file and rewrites its `session`; so does the
  `UserPromptSubmit` hook when it follows a `/rename` (a name that is not `<entrypoint or tag>:<topic>`, or is taken,
  is refused and said to the session once).
- **The rule:** `Bash(ws claude:*)`, which a tool may give the sessions it starts, so a session in manual mode
  keeps its brief without a question; `brief` writes only the brief of the session that runs it.

**The file:** Each brief is `<workspace>/.ws/agents/briefs/<stem>.json`, the stem the session's name with `/` as `__` and `:` as
`--` (`robots-sim/renderer:shadows` is `robots-sim__renderer--shadows`). Only `ws claude brief` writes it, under a
lock (`.<stem>.lock`), as `.<file>.tmp-<pid>` renamed over it. Tools read it with `ws claude brief read`, which
checks it and prints version 2 also for a file of version 1, written by hand by sessions started before the command.

```json
{
  "version": 2,
  "session": "robots-sim:docs",
  "goal": "Write the getting-started page.",
  "done": "The outline and two sections.",
  "next": "The build section; which theme waits for you.",
  "updated": "2026-10-16T09:00:00Z",
  "questions": [
    {"id": "q1", "text": "Which theme?", "options": [{"label": "dark", "detail": "matches the IDE"}, {"label": "light"}],
     "recommended": 0, "link": "docs/plan.md:42", "asked": "2026-10-16T08:59:00Z"},
    {"id": "q2", "text": "Keep the old script?", "side": true, "asked": "2026-10-16T08:59:30Z",
     "answer": "no", "answered": "2026-10-16T09:05:00Z"}
  ],
  "lastId": 2
}
```

- **`goal`:** from the session's scope; `null` without one. **`updated`:** the session's last `set`, `ask` or
  `drop`; a tool's writes leave it, so a tool dates the brief by it.
- **A question:** `id` (`q1`, `q2`..., never given twice: `lastId`), `text`, optional `options` (a `label` each,
  optional `detail`), `recommended` (an index into them), `link` (relative to the workspace, optional `:<line>`),
  `side`. Set by tools: `answer` with `answered` (the time), then `delivered` once typed into the session.
- **`read`:** set by `seen`, when the user read a brief that asks nothing; any write by the session clears it.

### Tasks

A **task** is one piece of work that needs several forks: one goal with acceptance criteria, split into
**subtasks** that forks do, and an **inbox** where the user approves the work at four **gates** and nowhere else
([ADR 0003](adr/0003-task-layer.md)). Subtasks can appear while the task runs: a fork that finds work outside its
subtask proposes one, and the lead or the user decides. Forks without a task keep working as above.

A task is the folder of the role `task` (`tasks/<package>/<name>/` by default), in the workspace that owns its main
package; the instance links each workspace's `tasks/` like its `plans/`. It holds one file per item, each with one
writer:

| File | What it is | Written by |
| --- | --- | --- |
| `task.md` | the goal, the acceptance criteria (`a1`, `a2`...), the lead, the status and the four gates, in its front matter | the user: `ws task new`, `close`, `criterion`, an answer to a gate item, or the editor for its text |
| `plan.md` | how the work is split, in what order | the lead |
| `contracts/<name>.md` | an interface several subtasks share, frozen once G2 is approved | its drafter until G2, then the user |
| `subtasks/s<N>.md` | a subtask: title, parent, fork, paths, status, why, who proposed it, the item that decides it; its "Handoff notes" section | the front matter: `ws task`; the notes: the owning fork, the one its `fork` names |
| `decisions/d<N>.md` | a reversible decision the lead took alone | `ws task decision add`, then the lead's text |
| `inbox/i<N>.md` | an item waiting for the user | `ws task` only |
| `reviews/r<N>.md` | a reviewer's report on a subtask's diff, evidence of an item | the reviewer: `ws task review add` |

Numbers are taken by creating the file with `O_EXCL`, so two forks proposing at once get two files; every write of
`ws task` is a temporary file renamed over the target, under the lock `.lock` of the task folder. The front matter
holds lists and maps as one-line JSON, which `ws.lib.frontmatter` reads back.

**Trackable files:** `task.md`, the subtasks and the inbox items are made trackable by
[mdtrack](https://github.com/caioaamaral/mdtrack) (`mdtrack init`), so they are named `task.trailer.md`,
`s<N>.trailer.md` and `i<N>.trailer.md`, and the user can take notes on their text with MdNotes. The notes and the
history live in a trailer after the file's last line, which only mdtrack, mdnotes and mdtrailer write: `ws task`
reads a file without it, and each write puts it back byte for byte. Without `mdtrack` installed, or in a task
started before, the files stay plain `<name>.md`; `ws task` reads and writes both, and `mdtrack init <file>`
converts one by hand. Every rule below holds for both names. Each command records one mdtrack round per trackable
file whose text it changed, `ws task <command>` (for example `ws task inbox approve`), its files sharing one round id,
so `mdtrack check` finds nothing changed by hand. A note mdnotes writes while a command rewrites the file is kept:
each write holds the trailer lock, the `flock` on the file's folder that mdtrailer's tools take too (mdtrailer 0.3.0
on), from its read to its rename, waiting up to `MDTRAILER_LOCK_WAIT` seconds (10); with an older mdnotes, the write
starts again when the file changed since it was read. A command that fails, `mdtrack init` included, removes the
files it made, so no half-made task, subtask or item stays behind.

**The gates:** G0 spec (`task.md` before any fork works on it), G1 decomposition (`plan.md` and the subtasks it
proposes), G2 contracts (`contracts/`, frozen once approved), G3 integration (the result against every criterion,
with the reviewer's report). A gate is `pending` (no item), `open` (an item waits), `approved`, or `changes` (a new
item, `--supersedes` the old one, reopens it; a new item for that gate without `--supersedes` is refused). The task is `spec` until G0 is approved, `active` until G3 is, then
`merging` while a PR of its subtasks is open, then `done`; `ws task close` sets `closed` for a task dropped before.

**The pull requests:** a subtask's fork records the PR it posted with `ws task subtask pr <task> s<N> <package>#<n>`
(several when the work spans packages); the front matter keeps each with its last known state, `prs: [{"ref":
"<owner>/<name>#<n>", "state": "open|merged|closed"}]`. Approved work is finished only once it is merged, so `ws task
subtask done` refuses while one is open, and so does a PR `gh` cannot read; a subtask that records none is done when
its fork says so. Approving G3 makes the task `merging` when a PR is still open, and `done` at once when none is. `ws
task prs <task>` reads the PRs again with `gh`: it asks the fork of a subtask whose PR was merged to mark it done, and
marks a `merging` task `done` once no PR is open; `subtask done` and `subtask pr` end with that same check. A PR closed
without a merge holds nothing back (it was dropped or replaced), nor do a parked subtask's. Nothing watches GitHub: a
merge is noticed at the next of these commands.

**The answers:** approving a gate item approves the gate; approving G1 or a `subtask-proposal` makes the subtasks it
refers to (for a G1 that names none, every proposed one) `active`, and answers the proposals they had; parking it
parks them; approving a `decision-batch` with `--veto d<N>` marks those decisions `vetoed`. Each answer is also sent
to the task's lead as a request ([Requests between sessions](#requests-between-sessions)): pushed by its ws inbox
when it runs with one, else left for its next start, even while it runs without one (`ws claude request --queue`).
Without a lead, the answer says so on stderr and still succeeds.

**Changes, and what follows them:** an item answered `changes` stays `changes`: it is the user's answer, kept. It
waits with the lead until a new item of the same type (and gate) names it with `--supersedes i<N>`, which writes
`superseded_by` into the old item and, for a gate, points the gate at the new item, `open` again. Until then `inbox
list` shows it after the open items, marked "(with the lead)", its JSON `status` `changes` and `with_lead` true; the
lead's start context lists it. An item is superseded once.

**The criteria** are the user's: `ws task criterion add|set|drop` change `task.md`'s `acceptance`, refused to a fork
on the task (`WS_TASK` set, or a task in its registry entry), the lead included, as the asks are. A new criterion
takes the next number; a dropped one stays in `task.md` with `dropped` (its time), out of `show`, `review add` and
every view, so an id is never given twice. A lead proposes a change with an item of type `criterion` (`--refs a<N>`
for the criteria it changes, the new text in `--text`); the user applies it with `ws task criterion ... --item i<N>`,
which approves that item, or answers it like any other. Each change is sent to the lead as a request.

**Approvals of commands:** a risky command of a fork (a force-push, a history rewrite) is approved by an item of type
`approval`. A worker sends its lead the exact commands; the lead opens the item with `--for s<N>` (or `--for lead`)
and one `--command` per command line, kept in the item as `fork` and `commands`. Each is one simple command, without
`;`, `|`, a redirection or a variable, and a force-push names the commit it replaces and the commit it pushes:
`git -C <dir> push --force-with-lease=<branch>:<sha> <remote> <sha>:refs/heads/<branch>`. `approve` refuses such an
item to every Claude Code session, found by its environment or its parent processes. The answer goes to the fork as a
request, and to the lead. The item grants no permission: the fork still meets Claude Code's usual prompt, because the
item is a file any program of the user could write, and the prompt is not.

**A subtask's owner** is its `fork`: set by `ws claude fork --task --subtask`, or by `ws task subtask assign <task>
s<N> --fork <session>` (the lead's or the user's, refused to a worker) when another fork did the subtask's work, for
example along with its own. A fork may own several subtasks: it writes the handoff notes of each (the guard lets it)
and marks each done. Assigning is refused while another fork holds the subtask and is not done, and for a parked one;
the fork assigned gets a request saying so.

| Command | What it does |
| --- | --- |
| `ws task new <name> --package <p> --goal "<line>" [--accept "<criterion>"]...` | Writes `task.md`, status `spec`, every gate `pending`. |
| `ws task list [--all] [--json]` | The workspace's tasks (every workspace's with `--all`): status, gates, subtask counts, open items. |
| `ws task show <task> [--json]` | Everything of a task: `task.md`, the plan, contracts, subtasks with their fork's state and PRs, decisions, the inbox, reviews; then the PRs still open, as `gh` gives them now (`--json`: as last recorded, since a tool polls it). It writes nothing. |
| `ws task prs <task> [--json]` | Reads the state of the subtasks' PRs with `gh` and records it; a `merging` task with none open is then `done`. |
| `ws task close <task> [--reason "<why>"]` | Status `closed`. |
| `ws task criterion add <task> "<text>" [--item i<N>]` | The user's: a new acceptance criterion, the next `a<N>`. With `--item`, approves that open `criterion` item. |
| `ws task criterion set <task> a<N> "<text>" [--item i<N>]` | The user's: the criterion's new text. |
| `ws task criterion drop <task> a<N> [--item i<N>]` | The user's: drops the criterion; its id is never given again. |
| `ws task subtask propose <task> --title "<t>" --why "<w>" [--parent s<N>] [--paths <glob>...] [--test "<command>"]` | A subtask `proposed`, and the `subtask-proposal` item that decides it. Run by a fork of the task, the parent defaults to its own subtask, the paths and the test command to the parent's. `--test` is what its fork's stop hook runs from the workspace root ([the lead, the reviewer and the hooks](#the-lead-the-reviewer-and-the-hooks)). |
| `ws task subtask approve\|park <task> s<N> [--note "<n>"] [--test "<command>"]` | The lead's or the user's direct answer; an open proposal about it alone is answered with it. `approve --test` sets its test command. |
| `ws task subtask test <task> s<N> "<command>"` | The lead's or the user's: the subtask's test command, whatever its status; `""` removes it. Its fork's stop hook runs it from the workspace root, and the reviewer in its worktree. |
| `ws task subtask assign <task> s<N> --fork <session name\|id>` | The lead's or the user's: that fork owns the subtask (its `fork`), writes its handoff notes and marks it done; it is told by a request. |
| `ws task subtask done <task> s<N>` | The owning fork (or the lead): its work is merged or handed back. Refused while a PR it records is open, or cannot be read. |
| `ws task subtask pr <task> s<N> <pr>...` | The owning fork's (or the lead's): the PRs the subtask waits for, in place of those it had; `""` removes them. Each is `<owner>/<name>#<n>`, `<package>#<n>` (the owner from the origin of `src/<package>`) or its URL. |
| `ws task decision add <task> --title "<t>" [--subtask s<N>]` | Writes `d<N>`, `taken`, for the lead to fill in. |
| `ws task review add <task> --subtask s<N> --range [<repo>@]<base>..<head> --verdict pass\|changes\|escalate [--criterion a<N>=met\|unmet\|unknown]... [--finding '<json>']... [--item i<N>] [--text "<report>"]` | Writes `r<N>`, the reviewer's report: each finding a JSON object `{"severity", "file", "issue", "confirmed"}`, a confirmed `high` one refusing `pass`. With `--item`, the review joins that item's `evidence`. It removes the review worktree of that subtask at the range's head. |
| `ws task review run [--worktree <path>] '<command>'` | The reviewer's: runs one shell command line (or, after `--`, a program and its arguments) in a review worktree's sandbox, the machine read-only but the worktree, a scratch HOME and `/tmp`; the worktree is the one the folder lies in, else `--worktree`. Exits with the command's code. |
| `ws task review prepare <task> s<N> --range <repo>@<base>..<head> [--json]` | The reviewer's worktree: a detached git worktree at `<head>`, `scratchpads/<package>/wt-review-<name>-s<N>-<short head>` (reused while it is at that head), and the test command to run there. Prints the path, then `run: cd <cwd> && <test>`; `--json` prints `{task, subtask, path, repo, base, head, reused, test, cwd, source, run}` ([the reviewer](#the-lead-the-reviewer-and-the-hooks)). |
| `ws task review prepare <task> [s<N>] --clean` | Removes the task's review worktrees (of one subtask with `s<N>`). |
| `ws task inbox add <task> --type <type> --title "<t>" [--gate G<N>] [--blocks <id>...] [--refs <id>...] [--evidence <path>...] [--supersedes i<N>] [--text "<what it asks>"] [--range <repo>@<base>..<head>] [--for s<N>\|lead --command '<line>'...]` | Opens an item: `gate` (with `--gate`), `contract`, `subtask-proposal`, `decision-batch` (its decisions in `--refs`) `criterion` (the criteria it changes in `--refs`) or `approval` (the commands in `--command`, whose fork runs them in `--for`). `--supersedes` names an item of the same type answered `changes`. |
| `ws task inbox list [--all] [--json]` | The open items, gates first (G0 to G3), then by how many active or proposed subtasks they hold back, then oldest first; then, marked "(with the lead)", the items answered `changes` that nothing supersedes yet; then, under `waiting in their session:`, the task forks waiting on the user in their own session ([the waits hook](#the-lead-the-reviewer-and-the-hooks)). |
| `ws task wait clear <task> <session>` | Removes the wait of a fork (its name or id): a refusal the user will not approve, an ended wait the user will not resume. Prints what it removed, or that there was none. |
| `ws task inbox diff <task> i<N> [--json]` | The item's `range` as hunks, each line with its numbers in the old and the new file ([the review page](#the-review-page)); exit 1 "no diff" without a range. |
| `ws task inbox approve <task> i<N> [--note "<n>"] [--veto d<N>]... [--comment "<file>:<n>=<text>"]... [--from-ask <n>=a<N>]...` | Approves an item, once, with the review's comments. |
| `ws task inbox changes <task> i<N> [--note "<n>"] [--comment ...]... [--from-ask ...]...` | Asks for changes, with a note, comments or both; the item waits with the lead until a new one supersedes it. |
| `ws task inbox park <task> i<N> [--note "<n>"] [--comment ...]... [--from-ask ...]...` | Sets it aside. |
| `ws task ask <task> i<N> [--line <file>:<n> \| --file <file>] "<question>" [--json]` | A read-only question on the item's diff, answered by the explainer; kept in `inbox/i<N>/asks/a<N>.md`, sent to no session. |
| `ws task asks <task> [i<N>] [--json]` | The asks of the task, or of one item, oldest first. |

`<task>` is `<package>/<name>`, or `<name>` alone when it is unique in the workspace; `ws -C <workspace> task ...`
reaches another one. Every command takes `--json`: a read prints the shapes of [Tasks as JSON](#tasks-as-json), a
write the object it wrote. A refusal goes to stderr with exit 1; a wrong use exits 2.

**A fork on a task:** `ws claude fork <entrypoint> [<topic>] --task <task> --subtask s<N>` starts a fork on an
active subtask, named `<entrypoint>:<task-name>-s<N>-<title>` when no topic is given (`robots-sim:bridge-s1-adapter`:
the task's name without its package, the subtask's title in lower case, an apostrophe dropped, other runs of
non-alphanumerics one dash, cut at a word to 30 characters); its lead, with `--lead`, `<entrypoint>:<task-name>-lead`.
When forks that are all done hold that name, the next one gets a number (`bridge-s1-adapter-2`, `bridge-lead-2`); a
fork never started gives its name up instead.
A subtask's fork is bounded by the subtask's paths (else the entrypoint's), what `--paths` adds, and its own
subtask file; its goal defaults to the subtask's title; the subtask names it in `fork`. A subtask whose fork is still running and
not done is refused, so the next fork takes over only once the first is done. `--lead` instead makes the fork the
task's lead (`lead` in `task.md`, refused while another lead is not done), bounded by the entrypoint's bounds (or
`--paths`) and the task folder. Either way the fork's `sessions.json` entry gets `task` and `subtask` (empty for the
lead), `list --json` shows them, and Claude Code starts with `WS_TASK` and `WS_SUBTASK` set; from inside a session the
handoff written for the fork carries `task`, `subtask` and `lead`, and its start command the options.

**Who holds a task's folder:** MdNotes offers a note to the running sessions whose bounds hold the noted file, so the
task's folder must be in the bounds of the session that answers for the task. `ws task new`, run from a session, adds
`tasks/<package>/<name>/**` to that session's bounds: the writer holds the folder while it writes the spec. `ws claude
fork --task <task> --lead` hands it to the lead: when it writes the lead's handoff, and again when the lead starts, it
drops each bound lying inside the folder from every fork that is not the task's own (its lead and its workers), and
prints what it dropped from whom. A task written with `--no-lead` (skill `ws:task`) stays with its writer until a lead
is forked. A bound wider than the folder (`**`, `tasks/**`), or one that is all a fork has, stays, because bounds have
no exclusions: for a running session the fork prints `<name> still holds <folder> (...)` and the `ws claude scope
--set-paths` that narrows it, to run from that session.

**What a fork on a task gets:** at `SessionStart`, the peers hook writes `WS_TASK` and `WS_SUBTASK` into
`$CLAUDE_ENV_FILE` for its shell commands, and adds `task.md`, its subtask file and the open items that concern it
(its subtask in their `blocks` or `refs`, `all` in their `blocks`, or raised by it; the lead sees every open item,
and the items answered `changes` that wait for it to supersede them)
to its context, with how task work is asked and answered. Its peers list first every running fork of the same task,
overlap or not, with its subtask's id, status and title, then the peers by overlap, those already listed left out.
The context says the rule of every task fork: the lead asks the user only through the inbox
(`ws task inbox add <task> --type <gate|contract|decision-batch|criterion> ...`), and a question outside a gate
becomes a decision that goes in one `decision-batch`; a worker never asks the user: it sends the question to the lead
(SendMessage), who answers it or puts it in the inbox. Neither asks with AskUserQuestion, `ws claude brief ask` or a
question its reply ends on ([the stop hook](#the-lead-the-reviewer-and-the-hooks)). `claude-metrics` records `task` and `subtask` in every event of the session.

#### The lead, the reviewer and the hooks

**A new task** comes from the skill `ws:task <goal>`: it picks the package and the name, writes the goal and
the criteria with `ws task new`, fills "Out of scope", opens the G0 item and offers the lead's fork.

**The lead** is the skill `ws:lead <task>`, run in the fork started with `--lead`: a top-level session, because it
forks the workers and a subagent cannot. On start it reads `task.md`, `plan.md`, `subtasks/` and `inbox/`. It alone
writes `plan.md` and the text of `decisions/`, and never `task.md` or a contract. It proposes the subtasks and opens
G1, forks a worker per active subtask (`ws claude fork ... --task <t> --subtask s<N>`), and triages what the forks
propose: reversible and inside one package, approved with a decision (`ws task decision add`, then `ws task subtask
approve`); touching a contract, a dependency or several packages, left in the inbox for the user; out of scope,
parked. It re-plans when a subtask is done or a contract changes.

**The reviewer** is the plugin's subagent `ws:reviewer` (`plugins/ws/agents/reviewer.md`: tools Read, Grep, Glob and
Bash, model opus). The lead runs it before G2, G3 and any contract item, once per subtask, with two lines and nothing
else: `subtask: s<N>` and `range: <repo>@<base>..<head>` (a third, `item: i<N>`, when the item is open already); the
task is `$WS_TASK`. It never sees a worker's transcript or notes. It checks the diff against `task.md`'s acceptance
criteria and the contracts, not against taste, reruns the tests on the head, and records its report with
`ws task review add`: each criterion met, unmet or unknown, its findings, and a verdict, `pass`, `changes` or
`escalate`. It never edits code: a hook (`reviewer-bash.py`) lets its shell run only builds and tests (amake,
`autoproj build|test`, colcon, cmake, ctest, make, a compiler, pytest, `python -m pytest|unittest`, `ws ci`, a test
program it built), read-only git and file reading, and `ws task show|review add|review prepare`; redirections into
files, command substitution and `sh -c` are refused.

**The reviewer's worktree:** a package's checkout is seldom at the head under review (a fork commits on its branch and
puts the checkout back), and the reviewer cannot check out a commit, so it never tests the checkout.
`ws task review prepare <task> s<N> --range <repo>@<base>..<head>` makes a detached worktree at `<head>` in
`scratchpads/<package>/wt-review-<name>-s<N>-<short head>`, with the subtask's `test`, if any, as the command to run
there (the repository's path replaced by the worktree's; else the `ws ci` jobs of the workspace's triggers, which test
the workspace's checkout, `source` `ci-triggers`). The reviewer works out how the package is built and tested from the
package itself (its CI workflow, README and scripts), so no list of package kinds is kept anywhere, and runs those
commands with `ws task review run [--worktree <path>] '<command>'`: in a `bwrap` sandbox where the machine is read-only
but the worktree, its git folder, a scratch HOME (in that git folder) and a private `/tmp`, with no display or session
bus and the network kept for installs. The hook allows `ws task review run` with any command; outside it, only its fixed
list of builds, tests and reads. A substitution (`$(...)`, backquotes) is refused unless single-quoted, since it would
run in the reviewer's own shell before the sandbox. `ws task review add` removes the worktree of the subtask and head it
records; `--clean` removes the rest. Claude Code gives no finer tool than "Bash" to a subagent's `tools:`, and a
plugin's agents ignore the `hooks` and `permissionMode` fields, so the restriction is a `PreToolUse` hook of the plugin
that reads the `agent_type` of the event (`ws:reviewer`).

**The guard** (`task-guard.py`) acts in sessions with `WS_TASK` only. A worker (`WS_SUBTASK` set) writes, in the task
folder, only its own subtask file; the lead (`WS_SUBTASK` empty) only `plan.md`, `decisions/` and `inbox/`; either
also the subtask files whose `fork` names it (its name in `sessions.json`, `ws task subtask assign`); a contract
only the worker whose bounds name it, until G2 is approved; nobody `task.md` or `reviews/`. Nobody changes the front
matter `ws task` writes: an Edit is applied to the file as it is and its front matter compared. Outside the task
folder, Write, Edit and NotebookEdit stay inside the session's bounds (its `paths` in `sessions.json`); files outside
the workspace are not its business. In Bash it checks only writes into the task folder (redirections, `tee`, `sed -i`,
`cp`, `mv`, `rm`, `touch`), since commands write build trees and logs no bounds name.

**The stop hook** (`task-stop.py`) keeps every task fork, the lead included, from ending its turn on a question to
the user: a last reply whose last line of prose ends with a question mark (code blocks, inline code and quotes left
out) blocks the stop once, and the reason gives the rule. The lead asks the user only through the inbox
(`ws task inbox add`); a worker never asks the user: it sends the question to the lead (SendMessage), who answers it
or puts it in the inbox. The stop that follows a block (Claude Code's `stop_hook_active`) is not checked for a
question again, so the hook blocks once in a row at most.

In a fork on a subtask that is neither parked nor done, it also blocks the stop while the subtask's "Handoff notes" are empty or the bounds' tests fail. The tests are the subtask's `test` command, run with
bash from the workspace root; without one, `ws ci` with the jobs the workspace's own `ci/triggers` names for the
subtask's paths; without either, the notes alone count. A passing run is kept against the git state (HEAD, status and
diff) of the repositories the paths lie in, and not repeated while it holds. After three blocks in a row
(`WS_TASK_STOP_BLOCKS`), the next stop goes through and the user is told what is missing; `WS_TASK_STOP=off` turns it
off, `WS_TASK_TEST_TIMEOUT` (600 s) bounds a run.

Once a fork's subtask is `done` (its own or one assigned to it), or for the lead its task, the hook checks nothing more
(no tests, no notes): the first stop after it is blocked once, asking for the skill `ws:wrap-up` and a last reply that
says the session is finished and waits for the user to close it; the stops after it go through, and the session never
ends itself. While the task is
`merging`, the lead's stops and those of a fork whose subtask is active first run `ws task prs <task>` (60 s at most),
so the last merge marks the task done without anyone running it.

**The waits hook** (`task-wait.py`) records that a task fork, the lead or a worker, waits on the user in its own
session, where nobody looks, so `ws task inbox list`, `ws task show` and the Tasks view show it. One wait per session,
in `$XDG_STATE_HOME/ws/waits/<session id>.json`, of three kinds:

- `permission`: a permission dialog left open, written at `PermissionRequest` and shown once its `Notification`
  (`permission_prompt`) comes, about 6 s later; it ends at the next `PostToolUse`, `PostToolUseFailure`, `Stop`,
  `Interrupt` or `UserPromptSubmit`.
- `denied`: a call auto mode refused (`PermissionDenied`, which raises no dialog). It ends only when the same call
  goes through (the user approved it in `/permissions`, "Recently blocked", and the fork retried it), or with
  `ws task wait clear`. A wait written over it keeps it, and it comes back when that one ends.
- `question`: a turn that ended on a question, by the stop hook's rule (`hooks/shared/reply.py`). It ends when the
  fork works again (`UserPromptSubmit`, `PreToolUse`, `PostToolUse`) or its next stop asks nothing.

`SessionEnd` drops a `permission` wait and marks the others `ended`; a reader takes a wait whose session is not
running as ended too, and an ended wait is answered by resuming the session (`SessionStart` with source `resume`
takes `ended` back). A wait is not shown once the fork's subtask is `done` or `parked`, nor the lead's once the task is
`done`. The hook does nothing outside a task fork, never blocks anything, and `WS_TASK_WAIT=off` turns it off.
`ws/hooks/test-task-wait.sh` checks it.

#### The review page

The window's review page of an inbox item with a `range` shows its diff (`ws task inbox diff`) with two things on
every line: a review comment and a read-only question. They are two channels, kept apart
([ADR 0003](adr/0003-task-layer.md), D10). A line is named `<file>:<n>`, `<n>` its number in the new file; a removed
line `<file>:-<n>`, its number in the old file; a whole file `<file>` alone.

**Review comments** reach the lead, and through it the worker, only when the user answers the item: each
`--comment "<file>:<n>=<text>"` of `approve`, `changes` or `park` is kept in the item's front matter (`comments`, one
line of JSON), and the request to the lead lists them, one per line, as `<file>:<n>: <text>`. `changes` needs a note
or a comment. A comment the user turned from an ask names it (`--from-ask <comment n>=a<N>`, the comments counted
from 1); the request then quotes the ask's question, the user's own words, never its answer.

**Asks** go to the explainer, the plugin's subagent `ws:explainer` (`plugins/ws/agents/explainer.md`: tools Read, Grep
and Glob, model sonnet), which explains what the code does and why, citing `file:line`, and never says what to change.
`ws task ask` takes the next `a<N>` in `inbox/<item>/asks/` with `O_EXCL`, writes the question `pending`, runs
`claude -p --agent ws:explainer --tools Read,Grep,Glob --no-session-persistence` from the workspace root without
holding the task's lock, and writes the answer (`answered`) or the reason (`failed`, then exit 1, the ask still
printed). The explainer gets the item's range, the hunk around the line (the file's hunks, or the list of files),
`task.md`, the subtask files the item refers to without their handoff notes, and `contracts/`: never a transcript, a
handoff or another ask. It runs with `WS_EXPLAINER=1` and `WS_ASK_FILE` set and without `WS_TASK`, `WS_SUBTASK` or the
calling session's id; `WS_EXPLAINER_CLAUDE` replaces the `claude` command (the tests use a stub) and `WS_ASK_TIMEOUT`
its 300 s. An ask sends no request and changes no other file.

**The asks stay out of the task's forks:** `ws task ask` and `asks` refuse a fork on the task (`WS_TASK` set, or a
task in its registry entry) and its subagents; `show` and `inbox list` give it its items with `asks` empty; its start
context never holds one. The guard refuses its Read, Grep and Glob of an `asks/` folder and its shell commands naming
`/asks/` or `ws task ask|asks` (best effort: a search of a wider folder still finds them). The explainer's own hook,
`explainer-guard.py`, refuses it every tool but Read, Grep and Glob, and those on other asks, `.ws/agents/` and
transcripts.

## Daily workflow

```sh
ws claude list                                                # what exists, what is running or stale
ws -C robots-sim claude fork robots-sim/renderer shape-setters   # start: robots-sim/renderer:shape-setters
ws -C robots-sim claude fork robots-sim sonar-plan --handoff .claude/handoffs/sonar-plan.md   # start from a handoff
ws -C robots-sim claude fork robots-sim lidar-topic --prompt "Rename the lidar topic"        # or from a sentence
ws claude request robots-sim:sonar-plan "The map format moved to docs/map.md"  # for a session not running now
ws claude peers robots-sim:sonar-plan                          # who runs alongside it, and what for
# ... work ...
ws claude resume robots-sim/renderer:shape-setters             # come back to it later
ws claude prune                                               # delete stale forks (asks first)
ws claude prune --done                                        # delete the forks whose goal is done
```

Before a task ends, Claude updates the package's rule file if the task changed one of its lasting facts (a pitfall
found, the architecture map, a new ADR), with the `ws:wrap-up` skill. The next fork of that package gets the new
version as soon as it reads a file of the package. If the task made what the entrypoint captured at setup wrong, the
skill also records a refresh request; `ws claude fork` then offers the refresh.

Handoffs (briefs a new session starts from) live where that session starts: `<workspace>/.ws/agents/handoffs/` (the
handoff role's path), and, until they are moved there, `<workspace>/.claude/handoffs/`; `ws` reads both. The
fork started from one (`ws claude fork --handoff`) archives it when it
marks its goal done (`ws claude scope --done`); archive by hand a handoff no fork was started from
([workspace-content](workspace-content.md#done-documents-are-archived)): a done document is never deleted.

## The ws claude command

`ws` is the CLI of this package, on `PATH` in `~/.local/bin` once `ws bootstrap` installs it (`uv tool install
--editable`)
([README](../README.md#commands)). `ws claude` acts on the active workspace (`ws activate`), else
`$CLAUDE_PROJECT_DIR` when it holds a `.ws/config` (a session and its hooks); `ws -C <workspace> claude ...` names
another. The `ws` plugin's hooks pass `-C "$CLAUDE_PROJECT_DIR"`.

| Command | What it does |
| --- | --- |
| `ws claude list` | Every session: name, kind (entrypoint, marked when it needs a refresh; fork of which entrypoint; legacy), state (running, active in the last 3 days, stale, or `done <date>` for a fork whose goal is done), last write, size. `--stale` shows only what could be pruned. `--all` lists every workspace `ws ls` finds, and needs no active workspace. `--json` prints it for tools ([For tools](#for-tools-the-json-list-requests-and-handoffs)). |
| `ws claude entrypoint add <package>` | Creates the package entrypoint (`workspace` creates the workspace entrypoint). `--session <id>` registers an existing session instead. |
| `ws claude refresh [<entrypoint>...]` | Recreates the named entrypoints from the current files, in parallel, deletes their old sessions and clears their refresh requests. Without a name, lists the pending refresh requests. `--request "<why>" [<entrypoint>]` records one (default: the entrypoint of the fork it runs in); `--hook` is the `SessionStart` hook form. |
| `ws claude entrypoint remove <name>` | Stops treating a session as an entrypoint (the session is kept). |
| `ws claude fork <entrypoint> <topic>` | Starts a fork in the workspace root named `<entrypoint>:<topic>` (an entrypoint given a tag with `entrypoint tag` uses `<tag>:<topic>`; a topic holding a colon is the whole name; `--name` names one session) and records where it came from, with its goal and bounds (`--goal`, `--paths`, `--handoff`: see [Sessions running alongside](#sessions-running-alongside)). The name is the terminal title, so VS Code's terminal list shows it (set `terminal.integrated.tabs.title` to `${sequence}`); Claude Code adds its ✳ mark. `--prompt "<text>"` (`-` reads stdin) is the first message: its first line is the goal unless `--goal` or `--handoff` gives one, and with `--handoff` it follows the handoff line. Run from inside a session, it writes a handoff for the fork instead of starting Claude, and needs `--prompt` or `--handoff` to make it whole ([Requests between sessions](#requests-between-sessions)); `fork --handoff` marks such a handoff started; `--start` starts it anyway, `--print` prints the command and records nothing. Options `ws` does not know go to `claude`; a plain sentence after the topic is refused, with a hint to use `--prompt`. `--task <task> --subtask s<N>` or `--task <task> --lead` starts it on a task ([Tasks](#tasks)). |
| `ws claude request <session> "<text>"` | Leaves a request for a session, taken at its next start, or at once by a running session's inbox ([Requests between sessions](#requests-between-sessions)); `--now` asks for it to be resumed at once; a session running without the ws inbox is refused, unless `--queue` leaves the request for its next start. `--list [--json]` shows the open requests; `--done <id>`, `--decline <id> [--reason <why>]` close one; `--take <id> [--by <who>]` marks a pending one taken, `--back <id> [--reason <why>]` puts a taken one back; `--hook` is the `SessionStart` hook form. |
| `ws claude handoff` | The handoffs asked for new sessions from inside a session ([Requests between sessions](#requests-between-sessions)): `--list [--json]` the open ones whose fork has not started, with their start command; `--take <handoff> [--by <who>]`, `--back <handoff> [--reason <why>]`, `--decline <handoff> [--reason <why>]`, by name or path. |
| `ws claude resume <session>` | Resumes a session by name, id or id prefix. |
| `ws claude context <session>` | What a session knows and where each piece comes from: instructions recorded in its transcript, what a new session would load now (CLAUDE.md chain, rules and their paths, the memory index), memory files read or written, files read and edited, context size. |
| `ws claude scope [<session>]` | Shows or sets a session's goal (`--goal`) and bounds (`--paths` adds globs, `--drop-paths` removes some, `--set-paths` replaces them, `--reset-paths` goes back to the entrypoint's); without a session, the one it runs in (`$CLAUDE_CODE_SESSION_ID`). `--done` marks its goal reached and archives its handoff; a new `--goal` clears it. |
| `ws claude brief <action>` | Keeps the brief of the session it runs in ([The brief](#the-brief)): `set --done <text> --next <text>`, `ask <text> [--option <label>[=<detail>]]... [--recommend <label>] [--link <path>[:<line>]] [--side]` (prints the new id), `drop <id>...`, `show [--json]`. For tools: `read <file>...` (each file checked, as JSON), `answer --answers <json>`, `delivered <id>...`, `seen`, each with `--session <name>`. |
| `ws claude peers [<session>]` | The running sessions whose bounds overlap a session's, with their goals; `--hook` is the hook form. |
| `ws claude rename <old> <new>` | Renames an entrypoint or a fork, in the registry, in its transcript and its brief (refuses running sessions, with the way round: close, rename, resume, or `/rename` from inside; and taken names). |
| `ws claude relocate <old-root> <new-root>` | After a workspace folder moved, with none of its sessions running: renames its Claude project folder, rewrites the `cwd` of every transcript record and the absolute paths in `sessions.json`; `--rename-sessions` also maps old names to the Docker scheme; `--dry-run` shows it. Per-folder trust in `~/.claude.json` is not moved: Claude asks again. |
| `ws claude rm <session>` | Deletes a session (asks first; refuses entrypoints and running sessions). A fork quit before its first message has no transcript, only its entry in `sessions.json`: `rm` drops that entry. Until then `list --json` shows it with `transcript` false, so a tool can mark it never started. |
| `ws claude prune` | Deletes stale forks (`--days`, default 14) and legacy sessions (asks first). `--done` deletes instead the done forks that are no longer running. |

Session transcripts are in `~/.claude/projects/<start folder>/<id>.jsonl`; running sessions are listed by Claude Code
in `~/.claude/sessions/`; entrypoints and forks are recorded in `<workspace>/.claude/sessions.json`. Sessions started
from a subfolder of the workspace ("legacy") live in other project folders and do not share the memory; `prune`
removes them. A sibling workspace whose path shares the prefix (`~/ws/robots-ue` next to `~/ws/robots`) is not taken
for one.

## Adding a package

`ws package new <name>` makes `src/<name>` in a `packages` workspace (see the [README](../README.md#commands)).
Then:

1. Write `<workspace>/.claude/rules/<package>.md`, starting with:

   ```
   ---
   paths:
     - "src/<package>/**"
     - "plans/<package-with-dashes>/**"
     - "issues/<package-with-dashes>/**"
     - "repports/<package-with-dashes>/**"
   ---
   ```

   Keep it short (under ~150 lines): it is loaded whole. Link to the long documents instead of copying them.
2. `ws claude entrypoint add <package>`.

## Keeping knowledge up to date

| It changed | Update |
| --- | --- |
| Workspace layout, a convention for every package | the workspace's `CLAUDE.md` |
| A package's design, pitfalls, a decision | the workspace's `.claude/rules/<package>.md` |
| How the user wants Claude to work | Tell Claude; it saves a memory |
| A design, an investigation | `plans/`, `repports/`, `docs/`, linked from the rule file |
| A procedure (build, test, checks, git) | Its skill in `~/ws/.claude/plugins/<plugin>/skills/<name>/SKILL.md` |
| The tooling (CLI, scripts, plugins, hooks) | This package, in a fork of its package entrypoint |

Memory should not repeat `CLAUDE.md` or a rule file; when it does, delete the memory.

## What Claude Code can read from .claude

Everything Claude Code can pick up from a project, where it lives, and how the workspaces use it. The same kinds of
files exist for the user in `~/.claude/` and then apply to every project.

| Kind | Where (project / user) | Loaded | Used here |
| --- | --- | --- | --- |
| Instructions | `CLAUDE.md` or `.claude/CLAUDE.md` / `~/.claude/CLAUDE.md`; `CLAUDE.local.md` for personal, unshared notes | Every session, at start; `@path` lines import other files | Each workspace's `CLAUDE.md` |
| Rules | `.claude/rules/*.md` / `~/.claude/rules/*.md` | At start, or with `paths:` only once a matching file is read | Package context and workspace-wide rules; the instance's rules in `~/ws/.claude/rules/`, loaded too as a parent folder's, say where the tool is and the conventions of every workspace |
| Memory | `~/.claude/projects/<start folder>/memory/` (written by Claude) | `MEMORY.md` index at start, entries when relevant | How the user wants Claude to work |
| Skills | `.claude/skills/<name>/SKILL.md` (one level, no subfolders) / `~/.claude/skills/<name>/` | The description at start; the body when the task matches or `/<name>` is typed | Mostly in the plugins below; a workspace or the instance keeps a loose one while it is tried out |
| Plugins | A folder with `.claude-plugin/plugin.json` bundling skills, agents, hooks or MCP servers; a plugin in `~/.claude/skills/<plugin>/` loads by itself (`claude plugin init <name>`) | At start; its skills are named `<plugin>:<skill>` | `ws`, `linter` in `~/ws/.claude/plugins/`, listed by the `ws` marketplace (see [The ws plugins](#the-ws-plugins)); `~/.claude/skills/caioaamaral/`: `caioaamaral:commit` |
| Subagents | `.claude/agents/<name>.md` / `~/.claude/agents/`; a plugin's `agents/` | When Claude delegates to that agent type | The `ws` plugin's `ws:reviewer`, which a task's lead runs before a gate ([Tasks](#the-lead-the-reviewer-and-the-hooks)) |
| Workflows | `.claude/workflows/*.js` | Run on request with the Workflow tool: a script that orchestrates several agents | Per workspace (for example `split-history-by-module.js`) |
| Commands | `.claude/commands/<name>.md` | Typed as `/<name>`; skills replace them | No |
| Settings and hooks | `.claude/settings.json` (shared), `.claude/settings.local.json` (personal) / `~/.claude/settings.json` | At start: permissions, environment, enabled plugins, hooks (commands run on events such as before a tool call) | Each workspace's `.claude/settings.json`: the allow rule for `ws claude`, the `ws` marketplace and the plugins it enables; read-only git is approved by the `ws` plugin's hook ([ADR 0001](adr/0001-git-permissions-hook.md)), and a workspace may add rules for read-only `gh`; the OpenTelemetry variables of [claude-metrics](claude-metrics.md) are in the user's settings; no hooks of its own (see [Hooks](#hooks)). The workspace holding this package also lets its sessions run the eval harness (`scripts/claude/eval/session-eval.py`, the `run.sh` of its experiments) and write `~/snapshot/ws/`, where the harness saves states |
| Output styles | `.claude/output-styles/*.md` | When selected | No |
| MCP servers | `.mcp.json` at the project root | At start, after approval | No file: `ws claude fork` and `resume` pass the ws inbox on the command line (`--mcp-config`, see [Requests between sessions](#requests-between-sessions)) |

### The ws plugins

The shared skills and hooks, and the ws inbox's channel, are three plugins in `plugins/` of this package (linked as `~/ws/.claude/plugins`), listed by a local directory marketplace
named `ws` (`.claude-plugin/marketplace.json`):

| Plugin | Skills | Enabled by |
| --- | --- | --- |
| `ws` | `ws:wrap-up`, `ws:amend`, `ws:presentation`, `ws:bench`, `ws:sanity`, `ws:remaining`, `ws:overview`; a skill per document role, `ws:plan`, `ws:report`, `ws:handoff`, `ws:issue`, `ws:pr` ([the content guide](workspace-content.md#the-skill-of-each-role)); `ws:task`, a new task from a one-line goal; `ws:lead`, a task's lead; `ws:route`, which picks the session to resume or the entrypoint to fork for a piece of work and only answers, as a JSON route; the subagents `ws:reviewer` and `ws:explainer`; and the [hooks](#hooks) | every workspace |
| `linter` | `linter:markdown`, `linter:mermaid` | every workspace |
| `ws-inbox` | none: the ws inbox as a channel | the user, opt-in ([The inbox without its question](#the-inbox-without-its-question)) |

A workspace's `.claude/settings.json` declares the marketplace (`extraKnownMarketplaces`) and enables the plugins it
needs (`enabledPlugins`), so they load only in sessions started there. The autoproj skills (`autoproj:build`,
`autoproj:test`, `autoproj:import`) are a user-level plugin from the dotfiles, linked to `~/.claude/skills/autoproj`,
not part of the marketplace. From the workspace root:

```sh
claude plugin marketplace add ~/ws/.claude/plugins --scope project
claude plugin install ws@ws --scope project
claude plugin install linter@ws --scope project
```

If `claude plugin list` on another machine does not show them, run these commands there. A plugin of a directory
marketplace is read from its folder, through the link too: an edited `SKILL.md` takes effect at the next session start or after
`/reload-plugins`, with no `claude plugin update`. Check an edit with
`claude plugin validate --strict ~/ws/.claude/plugins/<plugin>` (`~/ws/.claude/plugins` for the marketplace).

The user's own skills live in the `caioaamaral` plugin in `~/.claude/skills/caioaamaral/` and are called
`caioaamaral:<skill>` in every project. Only `~/.claude/skills/` loads a plugin by itself: the same folder in a
project's `.claude/skills/` is not found, nor are skills in subfolders (`.claude/skills/autoproj/build/`).

### Hooks

The hooks ship in the `ws` plugin (`ws/hooks/hooks.json`), so every workspace that enables it gets the same ones and
its `settings.json` holds none. Each but `git-gh.py` goes through `ws/hooks/run.sh <program> ...`, which does nothing
outside a workspace and runs `ws` or `claude-metrics` from `PATH`, else from `$XDG_BIN_HOME` or `~/.local/bin`, where
`ws bootstrap` installs them (Claude Code runs the plugin from a copy in its cache, where no path relative to the
plugin reaches the package). A program found in none of them turns its hooks off; the first `SessionStart` hook of
each (`run.sh --warn`) says so to the user, and the program's own failure never fails the session:

| Event | Command | Does |
| --- | --- | --- |
| `PreToolUse` (Bash) | `ws/hooks/git-gh.py` | Approves read-only `git -C <dir> <subcommand>` commands (an allow rule `git -C * ...` would also approve `git -C x -c <config> ...`, which can run any command, and Claude Code warns about it at every start); refuses a command combining `cd` and `git` (asking for `git -C`) and `gh -R <repo> <command>` (asking for `gh <command> -R <repo>`). `ws/hooks/test-git-gh.sh` checks its decisions. Why: [ADR-0001](adr/0001-git-permissions-hook.md). |
| `PreToolUse` (Bash) | `ws/hooks/reviewer-bash.py` | In the subagent `ws:reviewer` only (the event's `agent_type`), refuses every command but builds, tests, reading, `ws task review add\|prepare`, and Node's tests and the recorded test command inside a worktree `ws task review prepare` made ([the reviewer](#the-lead-the-reviewer-and-the-hooks)). `ws/hooks/test-reviewer-bash.sh` checks it. |
| `PreToolUse` (every tool) | `ws/hooks/explainer-guard.py` | For the explainer only (`agent_type` `ws:explainer`, or `WS_EXPLAINER` set), refuses every tool but Read, Grep and Glob, and those on other asks, `.ws/agents/` and transcripts ([the review page](#the-review-page)). `ws/hooks/test-explainer-guard.sh` checks it. |
| `PreToolUse` (Write, Edit, MultiEdit, NotebookEdit, Bash, Read, Grep, Glob) | `ws/hooks/task-guard.py` | In a session on a task (`WS_TASK`), refuses a write the task's owners table does not give it ([the guard](#the-lead-the-reviewer-and-the-hooks)), and any reading of the asks ([the review page](#the-review-page)). `ws/hooks/test-task-guard.sh` checks it. |
| `SessionStart` | `ws -C "$CLAUDE_PROJECT_DIR" claude peers --hook`, `... claude refresh --hook`, `... claude request --hook`, `... document --session-hook` | The session's goal, bounds and peers, how to keep its brief, and how to ask for a fork (its whole brief at once); its name for its shell commands, through `$CLAUDE_ENV_FILE`: `WS_SESSION_NAME`, which `mdtrack` and `mdnotes` (0.2.0 on) sign with; for a fork on a task, `WS_TASK` and `WS_SUBTASK` there too, its task, subtask and open inbox items, and its task's peers first ([Tasks](#tasks)); the refresh requests of its entrypoint; the requests other sessions left for it, marked taken; a warning, to the session and the user, when no document kinds are around the workspace ([the content guide](workspace-content.md#a-workspace-with-no-instance-around-it)). |
| `UserPromptSubmit` | `ws -C "$CLAUDE_PROJECT_DIR" claude peers --hook` | Speaks again when the peers change, or while goal and bounds are still inherited; follows a `/rename` (registry and brief; the session's shell commands get the new name at its next start, since Claude Code gives `$CLAUDE_ENV_FILE` to `SessionStart` hooks only), or says once why it did not; in a done session, says only that its goal is done. Each `ws` hook ends with `|| true`: a hook never blocks a prompt, even in a project that is not a workspace. |
| `Stop` | `ws/hooks/task-stop.py` | In every task fork, blocks once a stop whose last reply ends on a question, with the inbox rule; in a fork on a subtask, also blocks the stop until its tests pass and its handoff notes are written, three times in a row at most; once the subtask (or for the lead the task) is done, blocks one stop to ask for `ws:wrap-up` ([the stop hook](#the-lead-the-reviewer-and-the-hooks)). `ws/hooks/test-task-stop.sh` checks it. |
| `PermissionRequest`, `Notification` (`permission_prompt`), `PermissionDenied`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `Interrupt`, `UserPromptSubmit`, `SessionStart` (`resume`), `SessionEnd` | `ws/hooks/task-wait.py` | In a fork on a task, records that it waits on the user in its own session (a dialog, a refused call, a question) and when that ends ([the waits hook](#the-lead-the-reviewer-and-the-hooks)). `ws/hooks/test-task-wait.sh` checks it. |
| `SessionStart`, `UserPromptSubmit`, `Stop`, `StopFailure`, `SubagentStart`, `SubagentStop`, `PreCompact`, `PostCompact`, `Notification`, `SessionEnd` | `claude-metrics hook` | Records the event into the workspace's `metrics/raw/hooks/`, without the prompt's text; records the status line's cache when it changed; copies the transcript at `SessionEnd` and `PreCompact` ([claude-metrics](claude-metrics.md)). |

## For tools: the JSON list, requests and handoffs

Tools that show the sessions, such as an editor extension, read `ws claude list --json`, the request files and the
handoff files rather than the registry and Claude Code's files. So the terminal and the tool always agree, and the
rules (names, bounds, what counts as running) stay in one place. This section is the contract they rely on: fields
are added, never renamed or dropped without a new `version`.

### The JSON list

`ws [-C <workspace>] claude list --json [--all]` prints one object. Without `--all` it covers one workspace; with
`--all` every workspace `ws ls` finds. Times are ISO 8601 in UTC, ending in `Z`.

```json
{
  "version": 1,
  "generated": "2026-10-11T14:02:11Z",
  "workspaces": [
    {
      "name": "robots-sim",
      "path": "/home/me/ws/robots/robots-sim",
      "group": "robots",
      "kind": "autoproj",
      "channel": true,
      "entrypoints": [
        {
          "name": "robots-sim/renderer", "id": "743b3b3f-...", "tag": null,
          "needsRefresh": 0, "missing": false,
          "session": {"...": "a session object; null when missing"},
          "forks": [{"...": "session objects, the most recent first"}]
        }
      ],
      "sessions": [{"...": "sessions that are no entrypoint nor fork of one: kind session or legacy"}],
      "requests": [{"...": "the open requests (pending and taken), as `request --list --json` prints them"}],
      "handoffs": [{"...": "the open handoffs asked for new sessions, as `handoff --list --json` prints them"}]
    }
  ]
}
```

- **A workspace:** `path` is absolute; `group` and `kind` are `null` when `.ws/config` sets none. `channel` is true
  when `ws claude fork` and `resume` start its sessions with the ws inbox (`claude.channel`, on unless false), so
  Claude Code shows the channel's warning at their start, unless the plugin `ws-inbox@ws` is allowed ([Requests between sessions](#requests-between-sessions)).
  A workspace whose
  registry cannot be read appears as `{"name", "path", "error"}` only, so it does not hide the others.
- **An entrypoint:** `needsRefresh` counts its refresh requests; `missing` means its session's transcript is gone.

A session object:

| Field | Value |
| --- | --- |
| `id` | the session id (a uuid) |
| `name` | `<workspace>[/<package>][:<topic>]`, or null; a name given with `/rename` wins over the registry's |
| `kind` | `entrypoint`, `fork`, `session` (not in the registry) or `legacy` (started in a subfolder) |
| `entrypoint` | the fork's entrypoint, else null |
| `entrypointInferred` | true when the fork is not in the registry and its entrypoint was found from the transcript |
| `goal` | the goal from the registry, or null (always null for an entrypoint) |
| `paths` | the bounds in force: declared, else inherited from the entrypoint; `[]` for a legacy session |
| `pathsDeclared` | true when the session declared its bounds itself |
| `handoff` | the handoff it started from, relative to the workspace root, or null |
| `prompt` | the first message given with `fork --prompt`, or null |
| `done` | the date its goal was marked done, or null |
| `state` | `busy`, `idle`, `waiting` (stopped for the user), `not-running`; `unknown` when Claude Code's file has no status; a value Claude Code adds later passes through |
| `waitingFor` | what a `waiting` session waits for, as Claude Code writes it, else null |
| `pid` | the Claude Code process, or null |
| `statusUpdatedAt` | when Claude Code last changed the state, or null |
| `lastActivity` | the transcript's last change; for a fork with no transcript, the date it was recorded |
| `sizeBytes` | the transcript's size, 0 without one |
| `transcript` | false for a fork started but not yet past its first message (Claude Code writes the transcript then); when it is not running either, it was quit before one: never started, `rm` drops it |
| `pending` | the number of requests still pending for it (matched by its name) |
| `peers` | for a running session, the running sessions whose bounds overlap: `{"id", "name", "state", "workspace"}`, `workspace` null when it is the same; `[]` otherwise |
| `task`, `subtask` | only for a fork started with `fork --task` ([Tasks](#tasks)): the task, `<package>/<name>`, and its subtask, `s<N>`, empty for the task's lead; absent for any other session |

The state comes from the file Claude Code keeps for each running process, `~/.claude/sessions/<pid>.json` (its
`status`, `waitingFor` and `statusUpdatedAt`). That file is not documented by Claude Code, so a release may change
it; `ws` passes unknown values through rather than guessing.

### Request files

Each request is `<workspace>/.ws/agents/requests/<stem>/<id>.md`, the stem the session's name as for briefs (`/` as
`__`, `:` as `--`), the id the time it was asked, in UTC, and four random hex digits (`20261013T101500Z-a1b2`). Its
fields are in the frontmatter, its text, as written, is the body:

```markdown
---
for: robots-sim/renderer:shadows
from: robots-sim:sonar-plan
asked: 2026-10-13T10:15:00Z
state: taken
now: false
title: The map format moved to docs/map.md.
taken: 2026-10-13T11:02:00Z
taken_by: e348bd54-...
---
The map format moved to docs/map.md.
```

- **`for`:** the session's name; **`from`:** the asking session's name, `null` when a person ran the command.
- **`state`:** `pending`, then `taken`, then `done` or `declined`. Each state change writes its time: `asked`, then
  `taken` (with `taken_by`: the session id, or `pid <n>` for a tool), `done` or `declined`. `--back` removes `taken`
  and `taken_by`; `--back` and `--decline` add `reason`, one line.
- **`title`:** the text's first line, cut at 80 characters. A value YAML would read otherwise (with `: `, ` #`, a
  leading special character) is written as a JSON string.
- **Writing:** only `ws claude request` writes them: a new file is written as `.<id>.md.tmp-<pid>` and renamed to
  `<id>.md`, so a watcher of `*.md` never reads half a file.
- **Changing:** a state change holds the request's lock (`.<id>.lock` beside it) while it reads and checks the
  state, then renames the new version over the file. Two tools racing to `--take` one cannot both win: the second
  is refused (exit status 1).
- **Who takes what:** the `SessionStart` hook gives a session its requests that are pending or taken, so a `--now`
  request that a tool took before resuming the session still reaches it.

### Handoff files

A handoff asked from inside a session has the same kind of frontmatter: `from`, `for` (the fork's name),
`entrypoint`, `topic`, `goal`, `paths` (a JSON list), `asked`, `state` (`pending`, `taken`, `started`, `declined`),
with `taken`, `taken_by`, `started`, `declined` and `reason` as they are set. `handoff --list --json` and `list --json`
add `name` (the file's stem), `path` and `command`, the exact line that starts the fork
(`ws -C <workspace root> claude fork <entrypoint> <topic> --handoff <path> ... --start`; `--start` so the line starts
Claude even in a terminal that belongs to a session).

### Tasks as JSON

What `ws task list|show --json` and `ws task inbox list --json` print; the WS Sessions Tasks view reads nothing else,
and writes only through `ws task`. Every object carries `"version": 1` at its top; times are UTC, ISO 8601 with `Z`;
paths are absolute.

**A task, in a list:** `ws task list --json` prints `{"version": 1, "tasks": [<task>...]}`, the tasks with the most
open items first, then by name:

```json
{
  "id": "renderer/lidar-bridge",
  "workspace": "robots-sim",
  "workspace_root": "/home/me/ws/robots/robots-sim",
  "package": "renderer",
  "name": "lidar-bridge",
  "path": "/home/me/ws/robots/robots-sim/tasks/renderer/lidar-bridge",
  "file": "/home/me/ws/robots/robots-sim/tasks/renderer/lidar-bridge/task.trailer.md",
  "goal": "Bring the lidar into the renderer with under 5 ms added latency.",
  "lead": "robots-sim:lidar-lead",
  "status": "active",
  "gates": {
    "G0": {"name": "spec", "status": "approved", "item": "i1", "at": "2026-12-07T10:00:00Z"},
    "G1": {"name": "decomposition", "status": "approved", "item": "i4", "at": "2026-12-07T11:00:00Z"},
    "G2": {"name": "contracts", "status": "open", "item": "i8", "at": null},
    "G3": {"name": "integration", "status": "pending", "item": null, "at": null}
  },
  "next_gate": "G2",
  "subtasks": {"proposed": 1, "active": 2, "done": 1, "parked": 0},
  "inbox_open": 2,
  "inbox_with_lead": 0,
  "prs_open": [{"subtask": "s1", "ref": "someone/driver#12"}],
  "created": "2026-12-07T09:40:00Z"
}
```

- `path`: the task's folder; `file`: its own file, `task.trailer.md` (or `task.md`). A subtask's and an item's
  `path` is its file, whatever its name.
- `status`: `spec`, `active`, `merging` (G3 approved, a PR still open), `done` (then also `done`, the time) or `closed`
  (then also `closed`, the time, and `reason`). `prs_open`: the PRs recorded open, those of parked subtasks left out;
  `ws task prs` reads them again. A gate's `status`: `pending`, `open`, `approved` or `changes`. `lead` is `null` until a fork is made the lead.
- `next_gate`: the first gate not `approved`, or `null` once all are. With `--all`, `workspace` tells apart the
  tasks of several workspaces. `inbox_with_lead`: its items answered `changes` that nothing supersedes yet.

**A task, shown:** `ws task show <task> --json` prints `{"version": 1, "task": <task>, ...}`, the task as in the list
plus `acceptance` (the criteria in force: a dropped one is left out) and `body`:

```json
{
  "version": 1,
  "task": {"...": "as in the list", "acceptance": [{"id": "a1", "text": "The point cloud is drawn"}],
           "body": "the text of task.md below its front matter"},
  "plan": {"path": ".../plan.md", "exists": true},
  "contracts": [{"name": "Points.idl", "path": ".../contracts/Points.idl.md", "frozen": false}],
  "subtasks": [
    {
      "id": "s3", "title": "A point type", "parent": "s1",
      "fork": null, "paths": ["src/driver/**"], "test": "pytest src/driver",
      "status": "proposed", "why": "both sides share it",
      "proposed_by": "robots-sim:driver", "item": "i7", "prs": [],
      "created": "2026-12-07T16:51:00Z", "notes": "the Handoff notes section's text",
      "path": ".../subtasks/s3.trailer.md",
      "session": null
    }
  ],
  "decisions": [
    {"id": "d2", "title": "Draw at 60 Hz", "subtask": "s2", "status": "taken", "by": "robots-sim:lidar-lead",
     "created": "2026-12-07T15:00:00Z", "text": "the decision's text", "path": ".../decisions/d2.md"}
  ],
  "inbox": ["<item>, every status, oldest first"],
  "reviews": [
    {"id": "r3", "item": "i7", "subtask": "s3", "range": "abc123..def456", "verdict": "pass",
     "criteria": [{"id": "a1", "met": true}, {"id": "a2", "met": null}],
     "findings": [{"severity": "medium", "file": "contracts/Points.idl.md", "issue": "...", "confirmed": true}],
     "path": ".../reviews/r3.md"}
  ]
}
```

- A subtask's `session`: `null` when `fork` is empty, else `{"id", "state"}` from the workspace's registry and
  running sessions, `state` one of `running` (busy), `idle` (idle or waiting for the user), `stopped`, `done`, or
  `none` with `id` `null` when the fork named is not in the registry.
- A subtask's `test`: the command its fork's stop hook runs from the workspace root, or `null`. Its `prs`: `{"ref",
  "state"}` each, `state` `open`, `merged` or `closed`, as last recorded.
- A decision's `status`: `taken` or `vetoed`. A review's `verdict`: `pass`, `changes` or `escalate`; a finding's
  `severity`: `high`, `medium` or `low`; a criterion's `met`: `true`, `false`, or `null` when the review could not
  tell. A review is the reviewer's file, written by `ws task review add`: `show` passes its front matter's `item`,
  `subtask`, `range`, `verdict`, `criteria` and `findings` through.

**An inbox item:**

```json
{
  "id": "i7", "task": "renderer/lidar-bridge", "workspace": "robots-sim",
  "type": "subtask-proposal", "gate": null,
  "title": "A point type",
  "from": "robots-sim:driver",
  "blocks": ["s1"], "refs": ["s3"],
  "evidence": ["reviews/r3.md"],
  "status": "open", "note": "",
  "created": "2026-12-07T16:51:00Z", "answered": null, "supersedes": null,
  "superseded_by": null, "with_lead": false,
  "body": "what the item asks",
  "path": ".../inbox/i7.trailer.md",
  "blocked_count": 1,
  "review": {"id": "r3", "verdict": "pass", "findings": [], "criteria": []},
  "diff": {"repo": "/home/me/ws/robots/robots-sim/src/driver", "range": "abc123..def456",
           "files": [{"file": "driver/points.cpp", "added": 52, "removed": 6}]},
  "vetoed": [],
  "comments": [{"file": "driver/points.cpp", "line": 55, "side": "new", "text": "Clamp before publishing.",
                "from_ask": "a2"}],
  "fork": null, "commands": [],
  "asks": ["<ask>, oldest first"]
}
```

- `type`: `gate`, `contract`, `subtask-proposal`, `decision-batch`, `criterion` or `approval`; `gate` is `G0` to `G3` for a gate
  item. `from` is the session that raised it, `null` for the user's own shell.
- `status`: `open`, `approved`, `changes` or `parked`. `supersedes`: the item this one replaces; `superseded_by`: the
  item that replaced this one. `with_lead`: `true` for an item answered `changes` that nothing supersedes yet.
- `blocked_count`: how many active or proposed subtasks it holds back; `all`, a gate in `blocks`, and a gate item
  count every one.
- `review`: the first review among `evidence`, or `null`. `diff`: from the item's `range` front matter field
  (`<repo path>@<base>..<head>`, the path relative to the workspace or absolute, set with `inbox add --range`), by
  `git diff --numstat`, or `null`. `vetoed`: the decisions a `decision-batch` approval vetoed.
- `fork` and `commands`: of an `approval`, the session that runs the commands and the exact command lines, in order;
  `null` and `[]` for the other types.
- `comments`: the review's comments of the answer, `side` `new` or `old` (a removed line), `line` `null` for a whole
  file, `from_ask` the ask it was turned from or `null`. `asks`: its asks, as `ws task asks` gives them; empty for a
  fork on the task.

**The diff:** `ws task inbox diff <task> <item> --json` prints the item's `range` as hunks:

```json
{
  "version": 1, "task": "renderer/lidar-bridge", "item": "i7",
  "repo": "/home/me/ws/robots/robots-sim/src/driver", "range": "abc123..def456",
  "files": [
    {"file": "driver/points.cpp", "old_file": null, "status": "modified", "added": 52, "removed": 6,
     "binary": false,
     "hunks": [
       {"header": "@@ -40,6 +40,12 @@ void Reader::spin()",
        "lines": [
          {"sign": " ", "old": 40, "new": 40, "text": "  auto scan = take();"},
          {"sign": "-", "old": 41, "new": null, "text": "  publish(scan);"},
          {"sign": "+", "old": null, "new": 41, "text": "  if (scan.valid) publish(scan);"}
        ]}
     ]}
  ]
}
```

- `status`: `added`, `modified`, `deleted` or `renamed` (`old_file` set); a binary file has `binary: true`, no hunks
  and `added` and `removed` `null`.

**An ask**, in `ws task asks --json` (`{"version": 1, "asks": [<ask>...]}`, oldest first), in an item's `asks`, and
printed by `ws task ask --json` with `"version": 1`:

```json
{
  "id": "a2", "task": "renderer/lidar-bridge", "item": "i7",
  "file": "driver/points.cpp", "line": 55, "side": "new",
  "question": "Why is the covariance copied without its frame?",
  "answer": "Line 55 copies ...; the frame is set at line 61 (driver/points.cpp:61).",
  "status": "answered", "error": null,
  "created": "2026-12-08T10:00:00Z", "answered": "2026-12-08T10:00:21Z",
  "repeats": ["i3/a1"],
  "path": ".../inbox/i7/asks/a2.md"
}
```

- `status`: `pending`, `answered` or `failed` (`error` the reason). `file`, `line` and `side` are `null` for a question
  on the whole item; `line` is `null` for one on a whole file.
- `repeats`: the asks of the task's other items with the same question, compared lower case without punctuation or
  spaces at the ends: a question asked on several reviews says the handoff or the docs miss something.

**The inbox:** `ws task inbox list --json` prints `{"version": 1, "items": [<item>...]}`, the open items of the
workspace's tasks (every workspace's with `--all`), sorted gates first (G0 to G3), then by `blocked_count`, largest
first, then oldest first; after them, sorted the same way, the items with `with_lead` true (`status` `changes`).
Next to `items`, `waits` lists the task forks waiting on the user in their own session ([the waits
hook](#the-lead-the-reviewer-and-the-hooks)), oldest first, each `{session_id, session, role, subtask, task, workspace,
workspace_root, kind, what, ended, since}`: `role` `lead` or `worker` (`subtask` `null` for the lead), `kind`
`permission`, `denied` or `question`, `what` one line of at most 200 characters (the tool and its input, with auto
mode's reason for `denied`, or the question), `ended` true when the session ended or is not running (resume it to
answer). `ws task show --json` has the task's own `waits`, and each task of `ws task list --json` its `waiting`, how
many there are.

**Writes:** each prints one line and exits 0, or prints the reason on stderr and exits 1 (2 for a wrong use); with
`--json` it prints the object it wrote, with `"version": 1` (a task, a subtask, a decision, an item). The window
answers with `ws -C <workspace_root> task inbox approve|changes|park <task> <item> [--note "<n>"] [--veto d<N>]...
[--comment "<file>:<n>=<text>"]... [--from-ask <n>=a<N>]...`, and asks with `ws -C <workspace_root> task ask <task>
<item> [--line <file>:<n> | --file <file>] "<question>" --json`.

### Events for claude-metrics

`ws claude` records what it does to sessions for the claude-metrics tool, which joins them to the transcripts: one
JSON line per event in `<workspace>/metrics/raw/ws/<UTC day>.jsonl`, the workspace the command acts on (`~/ws`'s own
for the instance's sessions). Each is one append of one line, after the folder is made; a failure to write never
fails the command.

```json
{"time": "2026-10-16T18:27:40Z", "event": "fork", "workspace": "robots-sim", "session": "<the fork's id>",
 "name": "robots-sim:docs", "entrypoint": "robots-sim", "entrypoint_session": "<its id>",
 "handoff": ".ws/agents/handoffs/docs.md", "handoff_version": "<blob hash>", "goal": "...", "paths": ["docs/**"],
 "inherited_lines": 214}
```

- **The events:** `fork` (a fork started, not one asked from inside a session, which is a handoff), `resume`, `scope`
  (a new goal or bounds), `done` (`scope --done`), `refresh` (an entrypoint made again, with `old_session`),
  `rename` (with `old_name`, from `ws claude rename`, a `/rename` the hook follows or `relocate --rename-sessions`,
  in the workspace relocated to), `rm` (`started: false` for a fork never started, also one `fork` replaces or
  `prune` drops; `pruned`: `stale`, `legacy` or `done` for a started session `prune` deletes). A change to the
  registry is an event once it is saved. Every command that changes the registry loads and saves it under a lock on
  `sessions.json` itself, so a `/rename` the hooks of several sessions see is taken, and logged, once. Fields that do
  not apply are left out.
- **`inherited_lines`:** the lines of the entrypoint's transcript when the fork copies it: the fork's own lines start
  after them.
- **`handoff_version`:** git's blob hash of the handoff as written (`git hash-object`), before `ws` marks it started,
  for a file git does not track too.

## Files

```
ws/                        # this package; ~/ws links bin, lib, scripts, templates, doc and .claude/plugins to it
├── bin/ws, lib/ws/        # the CLI and its commands (ws.claude...)
├── scripts/               # linters/, render/, git/, network/, claude/eval/, lib/
├── doc/claude-code.md     # this page
└── plugins/
    ├── .claude-plugin/marketplace.json   # the ws marketplace
    ├── ws/                # skills/{wrap-up,amend,presentation,bench,sanity,remaining,overview,plan,report,handoff,issue,pr}/, hooks/{hooks.json,git-gh.py,test-git-gh.sh}
    └── linter/            # skills/{markdown,mermaid}/

<workspace>/
├── CLAUDE.md              # workspace instructions, loaded by every session
├── tasks/<package>/<name>/ # a task: task.md, plan.md, contracts/, subtasks/, decisions/, inbox/, reviews/ (ws task)
├── .ws/                   # config (name, kind, group: ws config), manifest (packages/: ws manifest), agents/
│                          # (requests/<session>/<id>.md, handoffs/, briefs/, written by `ws claude`)
└── .claude/
    ├── README.md          # what is specific to this workspace; links here
    ├── rules/             # context loaded by path
    ├── settings.json      # allow rules, the ws marketplace and the plugins it enables
    ├── workflows/         # saved multi-agent scripts
    ├── handoffs/          # briefs to start a new session from; never loaded on their own
    └── sessions.json      # entrypoints and forks, written by `ws claude`
```
