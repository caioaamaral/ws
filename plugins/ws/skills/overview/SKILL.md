---
name: overview
description: Write one page that says what is going on across every workspace under ~/ws, `~/ws/whiteboards/README.md`: the running sessions and where each stopped (from their briefs, or asked to the session, never guessed), the decisions and requests waiting for the user, the handoffs, plans, issues and PR drafts not started, and what changed lately. Use whenever the user wants an overview, a status of everything, "what is going on", "what is running", a newsletter of ~/ws, or is about to close their terminals and sessions to resume them later, even if they do not say "overview".
---

# An overview of ~/ws

The user reads this page to close every terminal and pick the work up later, or to see at a glance what runs where.
So it says, for each piece of open work, where it stands and what it waits for. Each line comes from the session's
own word (its brief, or its answer) or from the disk, never from memory. It covers every workspace, unlike
`ws:remaining`, which measures one task against its reference.

## 1. Declare the goal

`ws claude scope --goal "Overview of ~/ws in whiteboards/README.md" --set-paths '<WS_HOME>/whiteboards/README.md'
'<WS_HOME>/archived/whiteboards/**'`, with the paths written out and quoted, so the shell does not expand the glob.
`--set-paths` replaces the bounds inherited from the entrypoint, which would warn every peer for nothing.

## 2. Read what the sessions already say

The sessions record where they stand; read that before asking anyone.

- **The list:** `ws claude list --all --json` gives, for every workspace `ws ls` finds, each session's state
  (running, idle, waiting for the user, not running), goal, done date and `waitingFor`, the open requests between
  sessions, and the open handoffs whose fork has not started. One call; it writes nothing.
- **The briefs:** each session's brief, `<workspace>/.ws/agents/briefs/<session>.json` (the name with `/` as `__` and
  `:` as `--`), read with `ws claude brief read <file>...`: what is done, what comes next, and the questions still
  open for the user. A brief is the session's own word, as good as an answer.
- **Never** `ws claude scope <name>` on another session: it writes that workspace's `sessions.json`. Never another
  session's transcript to guess its state: its last message can be hours old.

## 3. Ask only what the briefs leave out

A message lands in the middle of a session's work, so send few and keep them short.

- **Who:** a running session with no brief, or whose brief is older than its last activity (`lastActivity` in the
  list). Idle sessions only: for a busy one, `SendMessage` with `notify_when_idle: true` and no message, and ask it
  when the notice comes. A session outside the workspaces (`ListAgents` shows it, the list does not) is asked the
  same way.
- **What:** the same message to each:

  ```text
  Status request for the ~/ws overview, from <this session>: your brief does not say where you stand. In at most 10
  lines, each a fact you checked, reply with SendMessage to `<this session>`:
  1. Goal, in one line, and whether it is done.
  2. Where you stopped: the last thing finished.
  3. What you wait for from the user: each decision or go, with the file and heading where it is written.
  4. What is left after that, and which handoffs or forks it goes to.
  5. Anything uncommitted or unsaved that closing your terminal would lose.
  Then bring your brief up to date (`ws claude brief set`). Change nothing else for this.
  ```

- **How long:** draft the page meanwhile (steps 4 and 5) and fold each answer in as it arrives. After 15 minutes,
  or sooner if the user asks, a session that has not answered is listed as silent, with its goal and its brief as
  they stand.

## 4. Gather, meanwhile

For each workspace of the list:

- **Documents:** the indexes of `plans/`, `issues/`, `prs/` and both handoff folders, `.ws/agents/handoffs/` (where
  `ws claude fork` writes them) and `.claude/handoffs/` (older ones). `<WS_HOME>/plans/`, `issues/` and `prs/` hold a
  link per workspace, so one folder each covers them all.
- **Reports:** the whiteboards, `<WS_HOME>/whiteboards/*/` (a review or a work list kept by a session), with the
  latest `ws:remaining` report in each, `remaining-<date>.md`, and the instance's own reports,
  `<WS_HOME>/reports/` (`ws:sanity`'s `sanity-<date>.md`).
- **Git:** for every repository under `src/` and `worktrees/`, and the workspace's own: `git -C <repo> status -sb`
  (branch, ahead, dirty count) and `git -C <repo> log --since=<a week ago> --all --oneline`. Never `cd` with `git`.
  Never fetch or pull: sessions work in these trees.
- **GitHub:** `gh pr view` / `gh pr list` for the open pull requests the documents name: state, the last review or
  comment and its date.
- **Recent documents:** the markdown changed in the last days outside `src/`, `build/`, `install/` and
  `scratchpads/` (`find ... -newermt`), for the news.

## 5. Write the page

`<WS_HOME>/whiteboards/README.md`, in the voice of the skill `caioaamaral:writing`. It is a snapshot with the date at
the top. The previous one is kept: before writing, copy it to
`<WS_HOME>/archived/whiteboards/overview-<its date>.md`, since the folder is in no git repository. Links are
relative to `whiteboards/`. Shape:

```markdown
# What is going on in ~/ws

<what the page is, the date, where each line comes from; how to resume a session>

> [!WARNING]
> <only for what cannot wait: data about to be lost, a deadline>

**Decisions asked only in a chat:** <that the page is their only written list; each is marked "chat only">

## <group>

### <topic: a pull request, a package, a plan>

<what it is, one or two sentences>

| Session | State | Goal | Where it stopped |

**Your decisions:** <one labelled bullet each: the brief question, or the file and heading where it is written>
**Requests and handoffs:** <the open requests between sessions; the handoffs to start, what each session does>
**Also open:** <plans, issue drafts, uncommitted work that must not be discarded>

## Sessions safe to close

<forks marked done whose terminal still runs, each with what to do first if anything>

## This week in ~/ws

<newest first: date, what landed, a link to the report or branch>
```

- **Organize by what the user works on,** not by workspace: a group, then a topic (a review and its helper sessions
  together, a package and its plans together). Ask the user for the grouping when the topics are not obvious.
- **Chat only:** a decision a session asked only in its chat, in no brief or file, goes on the page marked so; the
  page is its only written copy.
- **Do not lose work:** uncommitted files, local branches and stashes, each with whose they are; say "never discard"
  when a session says they are the user's own.
- **One number per quantity,** and the session's own figures (tests passed, commits) rather than recounting.

`lint-markdown` the page.

## 6. Report in the chat

The page's path, what needs the user first (the warnings, then the chat-only decisions), and which sessions are safe
to close. Closing terminals is the user's: this session cannot open or close VS Code terminals.
