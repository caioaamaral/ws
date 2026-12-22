# ws: Architecture

How the tool is built: where its files are and how it finds the workspaces, how a command runs, how the checks pick
their jobs, and how the Claude Code plugins reach every workspace. For using it, see the [README](../README.md).

## Contents

- [Purpose](#purpose)
- [Two folders: the tool and the workspaces](#two-folders-the-tool-and-the-workspaces)
- [Overview](#overview)
- [Components](#components)
  - [The command: bin/ws and lib/ws/](#the-command-binws-and-libws)
  - [Sessions: ws claude](#sessions-ws-claude)
  - [The checks: ci/](#the-checks-ci)
  - [The templates: templates/](#the-templates-templates)
  - [The plugins: plugins/](#the-plugins-plugins)
  - [Scripts: scripts/](#scripts-scripts)
- [Flow](#flow)
- [Decisions](#decisions)

## Purpose

Several workspaces, each built by its own tool, are worked on side by side, often by several Claude Code sessions at
once. `ws` gives them one layout and one set of commands, so that moving between workspaces, checking a workspace's
setup and starting a session work the same everywhere.

Out of scope: building and testing packages (autoproj, colcon, `unreal-dev` and each package's own build do that) and
updating sources (`aup`, `unreal-dev vcs update`).

## Two folders: the tool and the workspaces

The tool and the workspaces live in different places, and the code keeps them apart with two variables:

- **`WS_TOOL`:** where the tool's files are, this package. Each entry point finds it from its own path with every
  link resolved (`readlink -f`), so it is the clone, wherever it is. Code paths (`bin/`, `lib/`, `scripts/`, `ci/`,
  `templates/`, `plugins/`) are built from it.
- **`WS_HOME`:** where the workspaces are, `~/ws` unless set. The search for workspaces starts there, and the tool's
  own data next to them (`ws:sanity`'s reports in `reports/`, the whiteboards) goes there.

`~/ws` holds links into the package (`bin`, `lib`, `scripts`, `ci`, `templates`, `doc`, `.claude/plugins`). They exist for
the paths written down elsewhere: the marketplace path in every workspace's
`.claude/settings.json`, and the `~/ws/...` paths in skills and documents all keep working whichever clone they lead
to. The code itself never relies on them: deriving `WS_HOME` from the code's own place would make a clone outside
`~/ws` look for workspaces inside itself.

## Overview

```text
ws/
├── pyproject.toml          # the Python package ws (lib/ws) and claude_metrics, their console scripts, the test extra
├── bin/ws                  # runs ws.cli from this checkout, nothing installed (the ci jobs use it)
├── lib/ws/                 # the Python package ws
│   ├── cli.py              # the options before the command, help, the removed commands, the dispatch
│   ├── context.py          # what one run knows from its environment
│   ├── config.py           # git's config format, read and written without git
│   ├── workspace.py        # what a workspace is, the search, which one a command acts on
│   ├── roles.py            # roles, the lookup policy, templates
│   ├── console.py          # the one place that writes to the terminal
│   ├── documents/          # markdown (search, links, trailers), write, move, setup: ws document's work
│   ├── claude/             # the sessions: ws claude's modules, its command line in claude/cli.py
│   ├── lib/                # helpers that are not things of ws: frontmatter, files written whole or locked
│   ├── commands/           # one module per command (ws claude's is claude/cli.py)
│   ├── shell/              # what stays bash: the activated shell's start file, the wcd function
│   ├── common.sh           # the same rules in bash, for ci/run and the jobs that source it
│   └── completion.bash     # bash completion of ws and wcd
├── tests/                  # unit/, integration/ (recorded/: outputs from before the port), smoke/
├── ci/
│   ├── run                 # picks the jobs from what changed, runs them, writes the stamp
│   ├── triggers            # which paths trigger which jobs
│   ├── jobs/<job>.sh       # one check each
│   └── lib/                # a fake claude for the session tests, the completion driver
├── templates/              # the built-in templates: workspace/, instance/, package/, installed by ws bootstrap
├── plugins/                # marketplace ws: plugins ws (skills, hooks), linter (skills), ws-inbox (channel)
└── scripts/                # linters, mermaid rendering, git amend, network probe, session evaluation
```

## Components

### The command: bin/ws and lib/ws/

`ws` is the Python package `lib/ws/`, installed by `uv tool install --editable` so that `ws` on `PATH` runs the
checkout itself; `bin/ws` runs the same code from a checkout with nothing installed, which the checks use.
`ws.cli` reads the options that come before the command (`-C <workspace>`, `-q`, `-v`), then runs the command: a
module of `ws.commands` in the same process (an executable `lib/ws/ws-<command>`, which no command is any more,
would run the way git runs `git-<command>`, with `WS_TOOL`, `WS_HOME`, `WS_TARGET` and `WS_COMMAND` exported). A
command imports only the modules it needs, since the hooks run `ws claude` on every prompt and each import costs each
prompt its time.

The rules every command shares are written once, in `ws.workspace` and `ws.config` (`common.sh` repeats them in bash
for `ci/run`):

- **A workspace** is a folder holding `.ws/config`, a file in git's config format that `ws.config` reads itself.
- **The target workspace** is `-C`, else `WS_TARGET`, else `WS_ACTIVE` (an activated shell), else
  `$CLAUDE_PROJECT_DIR` when it holds `.ws/config` (a Claude Code session and its hooks). Never the current folder:
  a command run from the wrong place fails instead of acting on the wrong workspace.
- **The search** lists `ws.search` of the global config, or by default `$WS_HOME/`, `$WS_HOME/*/` and
  `$WS_HOME/*/*/`.
- **The console:** library code logs through `logging` and returns data; only the CLI writes to the terminal, warnings
  in yellow and errors in red on a terminal unless `NO_COLOR` is set.
- **A key applied:** a config key that changes something outside its file has one apply step, in `ws.apply`'s
  table. `ws config` writes the key, runs the step on the value it now has and prints what changed; a step that
  cannot run puts the file back as it was, and `--no-apply` writes the file alone. The one key so far is the global
  `metrics.telemetry`, whose step writes the user's Claude Code settings and starts or stops the receiver's user
  service (`ws.claude.settings`); `ws bootstrap` sets telemetry up through it.

`ws document` is `ws.documents`. `write` reads the roles and templates through `ws.roles`, and checks every kind with `mdquill kinds`
before it makes anything. `mv` rewrites links, which needs a real parser of markdown targets
(`ws.documents.markdown`), and it reads every markdown file of the instance (found through `grep` first, so a large
workspace costs little). It plans every
change against the files' present places, then moves, then writes, so a link is always resolved before its target
moves. `write` puts each document's row in mdquill's table of documents in its workspace's own scope,
`.ws/mdquill/` (`ws.documents.table`), and `mv` tells mdquill where the file went.

`ws activate` checks the workspace in Python, then replaces itself with a child bash and a generated rc file, filled
from `lib/ws/shell/start.bash` (the user's `~/.bashrc`, then the workspace's `env.sh`, then the exports and `wcd`,
whose text is `lib/ws/shell/wcd.bash`), so leaving the shell undoes everything: no deactivation code is needed.

`ws housekeeping` and `ws bootstrap` make the instance's links through `ws.lib.links`, and write the allow rules every
workspace's `.claude/settings.json` holds through `ws.claude.settings`, whose `check()` is also the job `settings`.

### Sessions: ws claude

`ws.claude` keeps the registry of a workspace's sessions in `.claude/sessions.json`: entrypoints (sessions prepared
once and only forked) and forks (where work happens), each fork with a goal, bounds (path globs) and a done state. It
reads Claude Code's own files to know which sessions run (`~/.claude/sessions/`) and where their transcripts are
(`~/.claude/projects/`). The hooks of the `ws` plugin call it to tell a session its peers, the running sessions whose
bounds overlap its own. Why sessions are organized this way: [Claude Code in the workspaces](claude-code.md).

Each module returns data and raises `ClaudeError` to refuse; only `ws.claude.cli` prints the commands' output (the
modules log their warnings, and the inbox server talks JSON-RPC on stdin and stdout itself), and a fork or a resume
comes back as an `Exec` the cli runs in ws's place. They all take a `Place`: the workspace acted on and the user's
Claude Code folders, found once (`-C`, `WS_TARGET`, `WS_ACTIVE`, `CLAUDE_PROJECT_DIR`, not resolved through links,
since Claude Code keys a project by the folder the session started in).

| Module | Holds |
| --- | --- |
| `place`, `text`, `registry`, `events` | the workspace and folders; times, sizes, colours; `sessions.json` and its lock; the events for claude-metrics |
| `sessions` | transcripts, running sessions, kinds and states, `find` by name, id or prefix |
| `bounds`, `peers`, `names` | bounds and goals, their overlap; the peers across workspaces; names, renames, `/rename` taken by the hook |
| `briefs`, `requests`, `handoffs`, `inbox` | the brief the window reads; requests between sessions; handoffs asked from inside a session; the MCP server that pushes requests |
| `entrypoints`, `fork`, `scope`, `cleanup` | setups and refreshes; fork and resume; goal, bounds, done and the handoff archived; rm and prune |
| `listing`, `context`, `relocate`, `hooks`, `cli` | `list` and its JSON; `context`; a moved workspace followed; the hooks' texts; the command line |
| `settings` | the OpenTelemetry variables in the user's settings and the receiver's user service, for `metrics.telemetry`'s apply step; the allow rules of a workspace's settings, and their `check()` |

### Tasks: ws task

`ws.task` keeps a workspace's tasks ([ADR 0003](adr/0003-task-layer.md)): folders of the role `task`
(`tasks/<package>/<name>/`), one file per subtask, decision, inbox item and review, their front matter written only by
`ws task`, each write under the task folder's lock and through a temporary file, each new number taken with `O_EXCL`.
It reuses `ws.claude`'s `Place` and registry, and its requests to tell the task's lead of each answer; `ws.claude`
calls `ws.task.session` back for `fork --task`, the start hook's context and the task's peers, and the brief's refusal
of a task fork's questions.

| Module | Holds |
| --- | --- |
| `store` | where tasks are (the role's path), finding one by `<package>/<name>` or `<name>`, the lock, the files and their numbers |
| `views` | the JSON objects of `list`, `show` and `inbox list` ([Tasks as JSON](claude-code.md#tasks-as-json)) and their text forms |
| `actions` | every write: new, close, the subtasks, decisions, inbox items and their answers with the review's comments, the request to the lead |
| `session` | a fork on a task: its checks, bounds and registry fields, `WS_TASK`/`WS_SUBTASK`, its peers within the task, its start context |
| `diff` | an item's `range` as hunks for the review page (`inbox diff`), from `git diff --raw -z` and the patch read by its hunk counts |
| `asks` | the review page's questions (`ask`, `asks`): the ask files, the explainer's context and run, `repeats`, and the refusal to a task fork |
| `cli` | the command line; only it prints |

### The checks: ci/

`ws ci` checks a workspace's setup and this package the way a CI pipeline would, on the user's machine. `ci/run`
compares files with a stamp written after the last passing run, maps each changed file to jobs through
`ci/triggers`, and runs those jobs:

- **Triggers:** one line per glob, relative to the workspace under test, or to this package with the prefix `~ws/`.
  `--tooling` checks the package alone, without a workspace.
- **Jobs:** `ci/jobs/<job>.sh`, one check each, getting `WS_ROOT`, `WS_HOME`, `WS_TOOL` and `CHANGED_FILES_FILE`
  (the change list, in a file so its length never matters).
- **Layers:** the jobs and triggers of this package, then of the instance that lists the workspace
  (`<instance>/ci/`), then of the workspace (`<workspace>/ci/`), a later layer's job replacing one of the same name.
  `ws ci` finds them and hands them to the runner ([The layers](../ci/README.md#the-layers)).
- **Isolation:** the runner unsets every variable a job could resolve a real workspace from, and fails the run if a job
  changed the workspace's session registry or rules. Jobs that need sessions use copies and a fake `claude`.

The jobs, their triggers and how to add one: [ci/README.md](../ci/README.md).

### The templates: templates/

`ws workspace new` copies `templates/workspace/` into a new workspace (`templates/instance/` for an instance), and
`ws package new` copies `templates/package/` into `src/<name>`, filling `{{name}}`, `{{kind}}` and the other
placeholders (`ws.roles.copy_template`). Two rules let one template serve every kind: a file named
`<file>@<kinds>` is copied only for those kinds, and lines between `{{#<kinds>}}` and `{{/<kinds>}}` are kept only for
them. It never overwrites a file. A trailing `.template` is dropped when copied: `.ws/config.template`, so the template
itself is never taken for a workspace, and `.gitignore.template`, so it does not ignore the template's own files in
this package.

`ws` never reads them from the package: `ws bootstrap` copies the package's `templates/` to
`~/.local/share/ws/templates/`, the folder for data a program installs and replaces on update, and the commands take
them from there, unless the instance or the workspace has its own `templates/<role>/`. The reason: `~/ws/templates/` belongs to the instance, and a
template a user put there must not land in the package's repository.

**The lookup:** `ws.roles` resolves a role and its template, and the helpers of `lib/ws/common.sh` (`ws_roles`,
`ws_role_get`, `ws_template_dirs`, `ws_template`) do the same in bash for the job `templates`. Both read
the roles and the policy (`lookup.scope`, `lookup.order`) from the instance's `~/ws/.ws/config`, a workspace's
additions from its own `.ws/config`, and look for `templates/<role>/` in the workspace, the instance and the
built-ins, in the policy's order. What the keys mean:
[Roles and templates](../README.md#roles-and-templates).

### The plugins: plugins/

`plugins/` is a Claude Code marketplace of type `directory`, named `ws`, with three plugins:

- **`ws`:** the skills of the workspaces' workflow (`ws:wrap-up`, `ws:amend`, `ws:presentation`, `ws:bench`,
  `ws:sanity`, `ws:remaining`, `ws:overview`), a skill per document role (`ws:plan`, `ws:report`, `ws:handoff`,
  `ws:issue`, `ws:pr`, see [the content guide](workspace-content.md#the-skill-of-each-role)) and the hooks (the git
  command guard, peers, refresh requests, the warning when no document kinds are around).
- **`linter`:** `linter:markdown` and `linter:mermaid`, which run the scripts' linters.
- **`ws-inbox`:** the ws inbox as a channel, opt-in
  ([The inbox without its question](claude-code.md#the-inbox-without-its-question)).

Each workspace declares the marketplace by the path `~/ws/.claude/plugins` and enables the plugins in its
`.claude/settings.json`. Claude Code loads a directory marketplace's plugins in place, through the link: tested on
2026-10-07 with Claude Code 2.1.292, a project whose `.claude/plugins` was a link to the marketplace got both plugins,
their skills and their `SessionStart` hooks. An edited skill takes effect at the next session start, with no update
step. Details: [Claude Code in the workspaces](claude-code.md#the-ws-plugins).

### Scripts: scripts/

Programs that run on their own, without `ws`, grouped by purpose: the markdown and mermaid linters, the mermaid
renderer, the amend helper behind `ws:amend`, a network probe for Claude Code, and the session evaluation harness
(`scripts/claude/eval/`). `ws bootstrap` links the three that are used as commands (`lint-markdown`, `lint-mermaid`,
`render-mermaid`). What each does: [scripts/README.md](../scripts/README.md).

## Flow

What happens when a Claude Code session starts in a workspace and runs a git command:

1. Claude Code reads the workspace's `.claude/settings.json`, finds the marketplace at `~/ws/.claude/plugins` (a link
   into this package) and loads the enabled plugins with their hooks.
2. The `SessionStart` hooks run `ws -C "$CLAUDE_PROJECT_DIR" claude peers --hook`, `... claude refresh --hook` and
   `... claude request --hook`: `bin/ws` resolves the workspace, `ws.claude` reads `.claude/sessions.json`, the
   running sessions and `.ws/agents/requests/`, and prints the session's goal, bounds, peers, the refresh requests of
   its entrypoint and the requests other sessions left for it, which Claude Code adds to the context.
3. On each prompt, `UserPromptSubmit` runs the peers hook again; it prints only when the peers changed or the bounds
   are still inherited.
4. Before each Bash command, `plugins/ws/hooks/git-gh.py` approves read-only `git -C <dir> ...` commands and refuses
   `cd ... && git ...` with the form to use instead ([ADR-0001](adr/0001-git-permissions-hook.md)).

## Decisions

Decisions are recorded as ADRs in [`adr/`](adr/README.md).
