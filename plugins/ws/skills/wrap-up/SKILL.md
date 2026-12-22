---
name: wrap-up
description: End-of-task step in a workspace under ~/ws that keeps a package's lasting context current in .claude/rules/<package>.md, issues/ and prs/, requests a refresh of the entrypoints it made stale, checks the markdown touched, then marks the session's goal done once it is reached (ws claude scope --done) and records the session's metrics (claude-metrics). Use before finishing any task that changed a package's design, architecture, conventions or known problems, found a pitfall, added an ADR, plan or report, or fixed or filed an issue, and whenever the user says "wrap up", "update the rules", "save what we learned" or "we are done".
---

# Wrap up a task

Sessions are disposable; what the next session knows about a package comes from files. Before ending a task, decide
whether it changed anything lasting, and if so write it down.

## 1. Decide what changed

List what the session touched, so no package is forgotten:

```sh
ws claude context "$CLAUDE_CODE_SESSION_ID"     # files read and edited, rules loaded, memory used
```

Lasting (write it down): a fixed fact or decision the user made, a new or moved module or class in the architecture
map, a pitfall hit and how to avoid it, a new ADR/plan/report/doc, an issue fixed or found.

Not lasting (leave out): branch names, PR numbers or state, commit hashes, "currently working on", step-by-step
history of the session. Git and GitHub hold those, and they go stale in a day.

Nothing lasting changed: skip steps 2 to 4 and say so in one line.

## 2. Update the rule file

`.claude/rules/<package>.md` (in the workspace root, `$WS_ROOT`) is loaded whole whenever a file of the package is
read, so keep it short (under ~60 lines; the hard limit is ~150) and link to long documents instead of copying them.
Keep its structure:

```markdown
---
paths:
  - "src/<package>/**"
  - "plans/<package-with-dashes>/**"
  - "issues/<package-with-dashes>/**"
  - "repports/<package-with-dashes>/**"
---

# <package>

One or two sentences: what it is, who uses it.

## Fixed facts
## Architecture map
## Pitfalls
## Where to look
```

- Fixed facts: decisions and constraints to respect; say "ask before going against it" where the user cares.
- Architecture map: modules, ownership, the one-line shape of the design; links to the full docs.
- Pitfalls: `symptom → cause → what to do`, one line each.
- Where to look: named relative links (`[architecture.md](../../src/<package>/doc/architecture.md)`).

Edit in place: replace a stale line rather than appending a correction. Remove facts that are no longer true.
Workspace-wide facts go in the workspace's `CLAUDE.md` or a shared rule (`packages.md`, `autoproj.md`), not here; user
preferences go in memory.

## 3. Issues and PR drafts

- `issues/<package-with-dashes>/`: archive an issue once it is fixed or filed (`~/ws/doc/workspace-content.md`,
  "Done documents are archived": moved to `archived/issues/<package>/`, its rows taken out of both indexes, a row in
  `archived/README.md` saying "fixed in <commit>" or "filed as <link>"); add
  a newly found problem as `NNNN-<slug>.md` (next number; frontmatter `kind`, `priority`, `found`; body: where, why
  it matters, suggested fix) plus its row in both indexes (format: `~/ws/doc/workspace-content.md`). The same holds for plans, ADRs
  and PR drafts: a document added or removed updates its package index and its kind index (`<kind>/README.md`).
- `prs/<package-with-dashes>/<branch>.md`: if a PR draft exists for the branch, bring its short summary in line with
  what the branch now does (details belong in the plan, not copied here). A plan whose work is done gets
  `status: implemented`.
- If the task posted the PR on GitHub, the plan ends (`~/ws/doc/workspace-content.md`, "Posting a PR ends its
  plan"): first move what must outlive it into the package's docs or README or the PR description, and postponed
  work into a new plan; keep the plan's ADRs. Then archive the PR draft and the plan, with the figures only it uses,
  under `archived/prs/<package>/` and `archived/plans/<package>/` (same layout, so links still work), repoint the
  links to them, take their index rows out and add one to `archived/README.md`. Ask the user before archiving a plan.
  Never delete a done document: archive it.

## 4. Request an entrypoint refresh

Every fork starts with its entrypoint's setup conversation: the setup prompt (`ws.claude.entrypoints` in the ws package),
the files the setup read on purpose (`.claude/README.md` for the workspace entrypoint `<workspace>`; `src/<package>/README.md` for
`<workspace>/<package>`) and the summary it replied with (purpose, branch, open work). Those stay frozen until the
entrypoint is refreshed. `CLAUDE.md`, rules and memory do not: a fork loads `CLAUDE.md` and memory again at start, and
a rule in its current version once it reads a matching file.

If this task made one of the frozen parts wrong or misleading, record why, so the user and the next fork see it:

```sh
ws claude refresh --request "<what changed, in one line>"                  # this session's entrypoint
ws claude refresh --request "<what changed, in one line>" <workspace>/<package>  # another one
```

Typical reasons: the setup prompt changed, the README the setup read was rewritten, the package's purpose or main
branch changed. A typo fix or a new section nobody's first task depends on is not one. Do not run
`ws claude refresh <entrypoint>` yourself: `ws claude fork` offers it to the user, and `ws claude list` shows the
entrypoint as needing a refresh.

## 5. Check and report

- Run the `linter:markdown` skill on every file you touched (`python3 ~/ws/scripts/linters/markdown.py <files>`),
  and `linter:mermaid` when they hold diagrams.
- Tell the user, in a short list, what you changed in each file, and any refresh request you recorded.

## 6. Mark the goal done

A session has one goal (`ws claude scope` shows it). Once it is reached, mark it done; this also archives the
handoff the session was started from (then take its row out of `.claude/handoffs/README.md`):

```sh
ws claude scope --done
```

The goal is reached when what it names is in place and checked (built, tests and `ws ci` passing, docs linted), and
nothing it covers waits on the session: no open question to the user, no step the handoff lists still to do. Not when
one task of a long session ends while the goal still covers more; not when the user still has to answer something.
Unsure: ask the user before marking it. A done session is no one's peer; the user gives it a new goal or closes it.
Say in the report that you marked it done.

## 7. A fork of a task: wait for the user

In a fork of a task (`WS_TASK` set), the stop hook asks for this skill once, when the fork's subtask is done (or, for
the lead, the task), which is only once its PRs are merged. Its goal is then reached: mark it done (step 6). After the
metrics, end on a last reply that says the session is finished and is waiting for the user to close it. Do not end the
session yourself, and do not start other work; the hook lets the stops after this one through.

## 8. Record the session's metrics

Last, so the record holds the whole session: copy the transcripts into the workspaces' metrics, build the tables and
read what the session spent of the plan ([claude-metrics](../../../../doc/claude-metrics.md)). Claude Code deletes
transcripts after `cleanupPeriodDays`; the copy in `raw/` is kept. Do it whenever the task ends, goal done or not; a
later run replaces both with the grown session. Skip the step when `claude-metrics` is not installed (`command -v claude-metrics`; `ws bootstrap` links it).

```sh
claude-metrics copy                              # every transcript that grew, with its subagents, and the *.trailer.md files that changed
claude-metrics build                             # the tables, each session's timeline and the plan's usage
claude-metrics timeline '<session name>' | tail  # as `ws claude scope` prints it, e.g. robots-sim/renderer:shadows
claude-metrics usage '<session name>'            # its tokens, cost and estimated points of the 5-hour and 7-day windows
```

- **Where it lands:** the transcript in `<workspace>/metrics/raw/transcripts/`, the timeline in
  `<workspace>/metrics/derived/sessions/<name>.jsonl`. The store holds every prompt and answer: it stays on this
  machine, never in a repository.
- **A fork's own part:** the build finds where a fork starts from its fork event, else from its `created` time in
  the registry, so nothing is passed for it.
- **Also copied without this step:** when a session ends or compacts, the `ws` plugin's hook copies its transcript;
  the step adds the copy at wrap-up and the build.
- **Every transcript, not only this one:** the plan's usage is fitted from what every session spent, so the copy
  takes all that grew.
- In the report, give the main session's API replies, tool calls and output tokens from the timeline, and its
  estimated points with the learning mark when `usage` prints one.
