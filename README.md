# ws

`ws` is a command line tool for a set of workspaces kept side by side under one folder, `~/ws`: it finds them,
opens a shell in one, runs the checks of its setup, and manages the Claude Code sessions that work in it. The package
also holds what those workspaces share: helper scripts, a workspace template, and the Claude Code plugins (skills and
hooks) that every workspace enables.

A workspace is any folder holding a `.ws/config` file. Each workspace builds its own way (autoproj, Unreal Engine with
`unreal-dev`, or packages that each build alone); `ws` does not replace those tools, it gives every workspace the same
layout, the same commands and the same Claude Code setup.

## Contents

- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Package layout](#package-layout)
- [Usage](#usage)
  - [One active workspace per shell](#one-active-workspace-per-shell)
  - [Commands](#commands)
  - [Workspaces and groups](#workspaces-and-groups)
  - [Workspaces as repositories](#workspaces-as-repositories)
  - [Roles and templates](#roles-and-templates)
  - [The instance's links](#the-instances-links)
  - [Writing and moving documents](#writing-and-moving-documents)
  - [The prompt](#the-prompt)
- [Development](#development)
- [Docs](#docs)

## Requirements

- **Linux with bash**, `git` and Python 3.12 or newer: `ws` is a Python package with no dependency outside the
  standard library.
- **[uv](https://docs.astral.sh/uv/)** to install it (`curl -LsSf https://astral.sh/uv/install.sh | sh`): `ws
  bootstrap` runs `uv tool install --editable`, which puts `ws` and `claude-metrics` on `PATH`, running the clone
  itself. Without uv, `ws bootstrap` links them to the clone's `bin/` instead. The specs also run through uv.
- **Claude Code** for `ws claude` and the plugins; the rest of the tool works without it. On Linux, Claude Code
  pastes images from the clipboard through `xclip` (X11) or `wl-paste` (Wayland, package `wl-clipboard`); without
  one, a pasted screenshot reads "No image found in clipboard" (`sudo apt install xclip`).
- **Optional:** the Mermaid CLI (`mmdc`) for `lint-mermaid` and `render-mermaid` ([scripts](scripts/README.md)),
  VS Code for `ws ide`, `mdquill` (with `kinds --json`) for `ws document write` (and `ls --json` for the
  `doc-links` check, which reads mdquill's tables itself without it),
  [mdtrack](https://github.com/caioaamaral/mdtrack) and [mdtrailer](https://github.com/caioaamaral/mdtrailer) for
  trackable files (`ws document`, `lint-markdown`).

> [!IMPORTANT]
> The workspaces live in `$WS_HOME`, `~/ws` by default, and the package is linked from there: `~/ws/bin`, `~/ws/lib`,
> `~/ws/scripts`, `~/ws/doc` and `~/ws/.claude/plugins` point into this package; `~/ws/ci` is the instance's own. Skills, settings
> and documents name those `~/ws/...` paths, so the links must exist (see [Quick start](#quick-start)).

## Quick start

Nothing goes in `~/.bashrc`. Once per machine, from a clone of this package:

```sh
for d in bin lib scripts doc; do ln -s "$PWD/$d" ~/ws/$d; done
mkdir -p ~/ws/.claude && ln -s "$PWD/plugins" ~/ws/.claude/plugins
~/ws/bin/ws bootstrap    # installs ws with uv, links its completion and the lint-* commands; installs the
                         # built-in templates; sets up trackable files and mdquill; adds the allow rules
ws ls                    # the workspaces it finds
```

On a new machine, one command clones an instance and every workspace it lists, then does the same (see
[Workspaces as repositories](#workspaces-as-repositories)):

```sh
ws/bin/ws bootstrap https://github.com/<user>/ws-<instance>.git ~/ws
```

`ws bootstrap` says what it installed and linked, and a second run changes nothing:

- **`~/.local/bin/ws` and `claude-metrics`:** the commands on `PATH` (Ubuntu's `~/.profile` adds `~/.local/bin`),
  installed by `uv tool install --editable <clone>`, so an edit in the clone is live at once; links to the clone's
  `bin/` when uv is missing. The hooks and the VS Code extension find `ws` on `PATH`.
- **`~/.local/share/bash-completion/completions/ws` and `wcd`:** the completion, loaded the first time `ws <TAB>` is
  pressed.
- **`~/.local/bin/lint-markdown`, `lint-mermaid`, `render-mermaid`:** the [scripts](scripts/README.md) the checks and
  the skills use.
- **`~/.local/bin/claude-metrics`:** the record of the Claude Code sessions and the tables built from it
  ([claude-metrics](doc/claude-metrics.md)).
- **`~/.local/share/ws/templates/`:** a copy of the package's `templates/`, the built-in templates `ws` reads (see
  [Roles and templates](#roles-and-templates)); a new `ws bootstrap` replaces it after an update.
- **git's drivers for trackable files:** in each repository that holds a `*.trailer.md`, packages excluded (see
  [Writing and moving documents](#writing-and-moving-documents)); run `ws bootstrap` again after cloning such a
  repository.
- **`.ws/mdquill` in mdquill's `[lookup] dirs`:** so `mdquill` finds the kinds of a workspace and of the instance
  in their `.ws/mdquill/` alone; and in `~/ws/.ws/mdquill/config`, the guards that send `mdquill write` of a plan or
  a report to `ws document write`.
- **`Bash(ws claude:*)` in each workspace's `.claude/settings.json`:** the allow rule that lets sessions run the
  `ws claude` commands its hooks ask for (the brief, the scope) without a question, added to every workspace `ws ls`
  finds when it is missing; `ws workspace new` writes it into a new workspace. It also lets `ws claude rm` and `prune` run
  unasked. The OpenTelemetry variables an older `ws` wrote there are taken out: Claude Code ignores them in a
  project's settings.
- **The telemetry of `claude-metrics`, once per machine:** with a workspace, while `metrics.telemetry` is unset in
  the global config (`~/.config/ws/config`), the OpenTelemetry variables that send every API request to
  `claude-metrics`' receiver go into Claude Code's user settings (`~/.claude/settings.json`), each one said in yellow
  on stderr, a value already there kept; the receiver's systemd user service is linked and started; the key is then
  `true`. The receiver keeps only the `ws` sessions' events. `ws config --global metrics.telemetry false` takes them
  out and stops the receiver, its data kept (before a first bootstrap, it keeps telemetry from being set up);
  `true` sets it up at once.

- **What is missing:** the commands `ws` needs or uses (`git`, `python3`, `claude`, `gh`, and a kind's own), listed
  with how to install them; `ws bootstrap` installs nothing outside `~/.local` but the receiver's user service.

`ws activate --print-wcd` prints the `wcd` function for dotfiles that want it in plain shells too; an activated shell
always has it.

## Package layout

```text
ws/
├── README.md               # what it is, how to use it, layout
├── CHANGELOG.rst           # notable changes per version
├── pyproject.toml          # the Python package: ws and claude_metrics, their commands, the test extra
├── bin/ws                  # ws from this clone with nothing installed (the checks run it)
├── bin/claude-metrics      # the record of the Claude Code sessions (doc/claude-metrics.md)
├── lib/ws/                 # the package ws: cli, config, workspace, roles, console, commands/, documents/,
│                           # claude/ (ws claude), lib/ (helpers), shell/ (the activated shell's start file,
│                           # wcd); common.sh (still sourced by ci/run), the bash completion
├── lib/claude_metrics/     # claude-metrics: the hook, the receiver, the copies, the tables, its tests
├── scripts/                # helpers that run alone: linters/, render/, git/, network/, claude/eval/, lib/
├── tests/                  # the specs: unit/, integration/, smoke/
├── ci/                     # ws ci: the runner, the triggers, the jobs
├── templates/              # the built-in templates (workspace/, instance/, package/), installed by ws bootstrap
├── plugins/                # the Claude Code marketplace ws: plugins ws (skills, hooks), linter, ws-inbox
├── doc/                    # how it works, the Claude Code setup, the document formats, the ADRs
├── .editorconfig           # editor formatting rules: UTF-8, LF, indentation
└── .github/                # PR template + issue forms (bug, enhancement)
```

## Usage

### One active workspace per shell

`ws activate <name>` opens a new interactive bash in the workspace: it sources `~/.bashrc`, then the workspace's
`env.sh`, exports `WS_ACTIVE`, `WS_ROOT` and `WS_NAME`, and stays in the current folder (`--root` goes to the
workspace root). Leaving it (`exit`, Ctrl-D, `deactivate`) is the deactivation, because the parent shell never saw
the workspace's environment. `ws activate <other>` from inside replaces the shell: shells do not nest.

Workspace commands act on the active workspace and fail outside one, with a line saying how to pick one.
`ws -C <name|path> <command>` acts on another without activating it, like `git -C`; scripts, hooks and the checks use
it. In a Claude Code session and its hooks, the workspace is `$CLAUDE_PROJECT_DIR` when it holds a `.ws/config`.
Nothing is guessed from the current folder, so a command never acts on a workspace by accident.

### Commands

`ws <command>` runs the module `lib/ws/commands/<command>.py` (`ws claude`: `lib/ws/claude/cli.py`). `ws help` lists the
commands that can run where you are, and the completion offers the same.

Anywhere:

| Command | Does |
| --- | --- |
| `ws ls` | Every workspace it finds: name, kind, group, path, which one is active. |
| `ws activate [--root] <name\|path>` | A shell in the workspace, as above; a path names the deepest workspace holding it, so `ws activate .` works from any folder inside one. |
| `ws exec <name> <command> [args...]` | One command in the workspace's environment, from any shell; the folder stays and the exit status is the command's. |
| `ws workspace new <name> --kind <kind>` | A workspace from the template `workspace/` ([the built-in](templates/workspace/README.md), unless the instance has its own), or an instance (`--kind instance`, the template `instance/`): a git repository with nothing committed, listed in the instance, the plugins installed (`--group`, `--path`, `--source`, `--branch`, `--url`, `--dry-run`). |
| `ws bootstrap [<url> [<path>]]` | This machine (the links of [Quick start](#quick-start)), then a workspace: cloned from `<url>` first, its upstream cloned, its housekeeping run, its build steps printed; on an instance, every workspace it lists. |
| `ws ide [<name>]` | Opens the workspace's `<name>.code-workspace` in VS Code; without that file it opens nothing and names the template it comes from. |
| `ws config --global ...` | The settings of `ws` itself, `~/.config/ws/config` (where to search for workspaces). |
| `ws document write <role> <name>` | A new document in the active workspace, placed as its role says (`--kind`, `--package`, `--title`, `-n`) ([Writing and moving documents](#writing-and-moving-documents)). |
| `ws document mv [-n] <old> <new>` | Moves a document, file or folder, and rewrites every link to it in every workspace and the instance. |
| `ws document roles [<role>]` | The roles of the active workspace, each with its kind and whether a document can be written from it; with a role, its fields, and exit 1 with the reason when it has no kind. |

In a workspace (active, or named with `-C`):

| Command | Does |
| --- | --- |
| `wcd [<name>] [<folder>]` | A shell function: `cd` to a workspace's root or a folder in it. |
| `ws deactivate` | Leaves the activated shell. |
| `ws config [--local] ...` | The workspace's `.ws/config`, with `git config`'s options (`--get`, `--list`, `--add`, `--unset`...); `workspace.root` and `workspace.active` are computed. |
| `ws manifest ...` | The packages linked in `packages/`, the workspace's working set (`list`, `available`, `add`, `remove`, `sync`). |
| `ws package new <name> [--kind <kind>]` | A package in `src/<name>` from the template `package/` (or `package-<kind>/`): a git repository with nothing committed, linked in `packages/`, added to the VS Code file. Only a `packages` workspace has one without `--kind`. |
| `ws status [--short]` | The workspace's repository: what is not committed or not pushed; on the instance, every workspace's too. |
| `ws claude ...` | Claude Code sessions: entrypoints, forks, peers, refreshes, requests left for a session that is not running (`request`) and handoffs for new ones (`handoff`) ([Claude Code in the workspaces](doc/claude-code.md)). |
| `ws task ...` | Tasks above forks: a goal with acceptance criteria in `tasks/<package>/<name>/`, its subtasks (`subtask propose\|approve\|park\|done`), the lead's decisions (`decision add`) and the inbox the user approves at four gates (`inbox add\|list\|diff\|approve\|changes\|park`, the answers with review comments on the diff's lines); read-only questions on a diff answered by the explainer subagent (`ask`, `asks`); `list` and `show`, `--json` on every command; `ws claude fork --task <task> --subtask s<N>\|--lead` starts a fork on one ([Tasks](doc/claude-code.md#tasks)). |
| `ws housekeeping [--check]` | Checks the layout (links, indexes, `COLCON_IGNORE`, `env.sh`, mdquill's lookup lines, posted PR drafts) and fixes only the mechanical problems; `--check` changes nothing. |
| `ws ci [<job>...]` | The [checks](ci/README.md) of the workspace and of this package, in layers: this package's jobs, the instance's, the workspace's own (`--all`, `--list`, `--live`). |

Commands that were removed print what replaces them, for example `ws root` (now `ws config workspace.root`),
`ws new` (now `ws workspace new`) and `ws setup` (now `ws bootstrap`).

### Workspaces and groups

A workspace is a folder holding `.ws/config`, in git's config format:

```ini
[workspace]
	name = robots-sim     ; session names: robots-sim, robots-sim/<package>, robots-sim:<topic>
	kind = unreal-dev     ; autoproj | unreal-dev | packages | instance
	group = robots        ; the folder ~/ws/<group>/ that holds it (none for a workspace alone)
```

```sh
ws config workspace.root                          # the root (computed)
ws -C robots-sim config --list                    # another workspace's settings
ws config --global --add ws.search '~/other/*/'   # where else to find workspaces
```

**Groups:** the workspaces of one project sit together in `~/ws/<group>/`; a workspace alone has no group and sits
directly in `~/ws/`. By default `ws` searches `~/ws/` itself, `~/ws/*/` and `~/ws/*/*/`; `ws.search` in the global
config replaces that list.

**The instance:** `~/ws` itself is a workspace of kind `instance` (its `.ws/config` names it, for example `hub-1`):
it holds the others, so its sessions, its checks (`ws ci`) and its housekeeping leave the workspaces nested in it
out. A workspace with `workspace.isolated = true` ignores the instance: `ws` reads nothing of it for that workspace,
and `ws housekeeping` lists the instance's `CLAUDE.md` and rules in the workspace's
`.claude/settings.local.json` (`claudeMdExcludes`), so its sessions load none of them. Such a workspace, like one
cloned alone outside any instance, sees none of the instance's document kinds either: its plan, report and handoff
skills are off, and a session that starts there is told so
([A workspace with no instance around it](doc/workspace-content.md#a-workspace-with-no-instance-around-it)).

**Kinds:** `autoproj` and `unreal-dev` workspaces have a buildconf and an `env.sh`; in a `packages` workspace each
package in `src/<package>/` builds on its own, with no shared environment; `instance` is the folder that holds them
all. Each workspace has its own `README.md`,
`CLAUDE.md`, `.ws/`, `.claude/`, and its `plans/`, `issues/`, `prs/`, `repports/`, `scratchpads/` and `archived/`
([the document formats](doc/workspace-content.md)).

### Workspaces as repositories

Each workspace is a git repository of its own, and so is the instance. A workspace's repository tracks what is
workspace-only: `CLAUDE.md`, `README.md`, `.ws/`, `.claude/`, the document folders, `tools/`, `scripts/`, `ci/`,
`archived/`, its VS Code file. Its `.gitignore` ignores everything else and lists those: never `src/` (each package
has its own repository), never a wrapped upstream's clone, nor what a build or a machine makes again (`build/`,
`install/`, `.local/`, the build's `env.sh`, `scratchpads/`), the sessions' state of this machine
(`.claude/sessions.json`, `settings.local.json`) or report data (bags, videos, captures under `results/`). A figure a
report's README shows is copied into the report's `images/`, never linked inside `results/`. A session transcript an
eval run leaves in `results/` (`stream.jsonl`) moves to the workspace's `metrics/raw/transcripts/<results>/`, next to
the sessions' transcripts and under its path in `results/` (`<results>` is the results folder's path in the
workspace with its slashes as dashes), ignored like the raw metrics, and `results/` keeps a link to it.

The instance lists its workspaces, and a workspace that wraps an upstream kept by another team (an autoproj or
unreal-dev buildconf) names it, so that `ws bootstrap` can clone both:

```ini
; ~/ws/.ws/config
[workspace "robots-sim"]
	path = robots/robots-sim
	url = https://github.com/someone/ws-robots-sim.git
; robots/robots-sim/.ws/config
[source]
	url = https://github.com/robots-team/robots-buildconf.git
	branch = main
	path = robots_buildconf    ; where it goes in the workspace, ignored by the workspace's repository
```

A name is lowercase letters, digits and dashes, starting with a letter; a workspace's repository is `ws-<name>`, and
never carries the instance's name, since a workspace can move to another instance.

**Sessions stay on the machine.** Claude Code keeps a session's transcript and its memory in
`~/.claude/projects/`, outside every repository, so a clone on another machine has the workspace's documents and
rules but none of its sessions, and `ws claude resume` there finds nothing; `.claude/sessions.json` is ignored for
that reason. `ws claude refresh` makes the entrypoints again from the workspace's files.

**Manifest:** `.ws/manifest` lists the packages linked in `packages/`, one section each:

```ini
[package "renderer"]
	path = src/renderer
```

### Roles and templates

A **role** says how one kind of document is placed in the workspaces: where it goes, which kind of document it is,
whether it is one file or a folder made from a template. Roles are the instance's data, in `~/ws/.ws/config` (the
**instance** is `~/ws` itself, the folder that holds the workspaces), so another instance can place its documents
otherwise:

```ini
[lookup]
    scope = document        ; whose roles apply: the workspace the document goes in (or session: where it started)
    order = inner-first     ; the workspace's role or template before the instance's (or instance-first)
[role "plan"]
    path = plans/<package>/<name>/
    kind = plan             ; the kind written in the document's frontmatter
    shape = folder          ; folder (from the template plan/) or file
    track = true            ; a trackable file, <name>.trailer.md
    final = false           ; true: a workspace may add keys to the role, not replace it
[role "task"]
    path = tasks/<package>/<name>/
    kind = task
    shape = folder
    made-by = ws task new   ; a command makes its documents: no template, and ws document write refuses the role
```

A workspace may add roles, or replace a role's keys, in its own `.ws/config`. A workspace with
`workspace.isolated = true` reads nothing of the instance.

A role's **template** is the folder a document of that role starts from. `ws` looks for `templates/<role>/` in three
places, in the order `lookup.order` gives (a `final` role skips the workspace's):

- **The workspace's:** `<workspace>/templates/<role>/`, for a workspace that places a document its own way.
- **The instance's:** `~/ws/templates/<role>/`, a real folder of the instance, never touched by an install.
- **The built-ins:** `~/.local/share/ws/templates/<role>/`, the package's `templates/` that `ws bootstrap` installs:
  `workspace/` and `instance/` (`ws workspace new`), `package/` (`ws package new`). `ws` never reads a template from
  the package's source.

### The instance's links

The instance shows every workspace's documents in one place through links: `~/ws/plans/<group>/<workspace>` points
at that workspace's `plans/`, `~/ws/experiments/<workspace>.<report>` at one of its report folders. Which links it
holds is the instance's data too, one `[link "<name>"]` section each in `~/ws/.ws/config`:

```ini
[link "plans"]
    at = plans/<ws path>    ; where the link goes, in the instance
    to = <ws path>/plans    ; what it points at, in each workspace the instance lists
    each = workspace        ; one per workspace
[link "experiments"]
    at = experiments/<ws>.<report>
    to = <ws path>/repports/<report>
    each = report           ; one per folder in the parent of to
```

`<ws path>` is the workspace's path below the instance (`robots/robots-sim`), `<ws>` its name. The instance template has
eight: `plans`, `issues`, `prs`, `tasks`, `scratchpads`, `experiments`, `metrics` and `ci`, the last beside the instance's
own jobs in `~/ws/ci/` (see [The layers](ci/README.md#the-layers)): its `keep = jobs triggers` names the
instance's own entries there, and a workspace whose path would take one, or go below one, gets no link and is reported.
`ws -C <instance> housekeeping` (and
`ws bootstrap` on an instance) applies them: it makes a link only where its target exists, never replaces a file or
folder in the way, never removes a link (a stale one is reported), and keeps every path inside the instance; a
section that would leave it is reported and skipped. An instance with no `[link]` section gets no links. A
workspace's own housekeeping writes nothing outside it and says when the instance's links to it are behind.

### Writing and moving documents

`ws document write` starts a document where its role puts it, so no one places plans or reports by hand:

```sh
ws document write report grip --package arm --kind check   # experiments/arm/grip/, from the template report/
ws document write issue slow-grip --package arm            # issues/arm/0003-slow-grip.md, the next number
```

- **The place:** the role's `path`, with `<package>`, `<name>`, `<branch>` and `<number>` (the next free one,
  counting the same folder under `archived/`) filled in. A document that exists is never written over.
- **The files:** a file role is one file; a folder role copies its template, `{{name}}` filled in.
- **The content:** each file whose frontmatter names a kind is written by `mdquill write`, which prints the
  guidelines to write it in; `ws` shows them once, at the end. `--kind` replaces the role's own kind with one that
  extends it, such as a `check` report.
- **Checked first:** every kind is looked up before anything is made, so a missing kind leaves nothing half done.
- **Trackable:** a `<name>.trailer.md` of the template, or a file role with `track = true`, gets `mdtrack init`.
- **mdquill's kinds:** `ws bootstrap` adds `.ws/mdquill` to mdquill's `[lookup] dirs`, so mdquill finds the kinds of
  `<workspace>/.ws/mdquill/` and `~/ws/.ws/mdquill/` by walking up from the document. `ws housekeeping` writes the
  lookup policy into those scopes' configs: `[lookup] root = true` in the instance's, with `order = outer-first`
  when `lookup.order = instance-first`, and `root = true` in an isolated workspace's (ADR 0002, D3).
- **Made by a command:** a role with `made-by` (the `task` role above) is refused, and the command named: a task is
  written by `ws task new` alone, and a copied template would make a folder `ws task` does not know.
- **In front of mdquill:** `ws` runs `mdquill write` with `MDQUILL_VIA=ws document write`. `ws bootstrap` writes
  `[kind "<kind>"] via = ws document write` into `~/ws/.ws/mdquill/config` for the kinds of the folder roles (a
  plan, a report), so `mdquill write report` alone refuses and names `ws document write`: started that way, the
  document would miss its folder, its template's other files and `mdtrack init`. mdquill applies the guard to the
  kinds that extend one too (a `check` report). A `made-by` role's kind gets its command as `via` instead. The
  other kinds (an ADR, a package's README) stay open.

Documents link to each other across the workspaces, so moving one by hand breaks every link to it. `ws document mv`
moves it and fixes them:

```sh
ws document mv -n plans/arm/plan.md plans/arm/plan/plan.trailer.md   # what would change
ws document mv repports/arm/grip experiments/arm/                    # a folder, into experiments/arm/grip
```

- **Every link follows:** links to the document, or to a file inside a moved folder, are rewritten in the markdown of
  every workspace and of the instance, relative or `~/` alike. Paths are compared at their real place, since the
  instance shows workspace documents through links. Links in code stay as written.
- **The moved files keep their links:** a file that changes depth gets its own relative links rewritten.
- **git keeps the history:** a file git tracks moves with `git mv`.
- **To `<name>.trailer.md`:** a plain `.md` moved to a trackable name becomes a trackable file, through
  [mdtrack](https://github.com/caioaamaral/mdtrack)'s `init`; without `mdtrack` installed the move is refused.
- **Not searched:** the packages (`<workspace>/src/`), which never link to workspace documents, and the scratchpads.

A trackable file carries its history in a trailer after its last line. Two git settings keep that trailer out of the
way, and `ws bootstrap` writes both in each repository that holds such a file:

- **Diffs without the trailer:** a diff driver whose `textconv` is `mdtrailer cat`, so `git diff` and `git log -p`
  show the document alone. Hosted pull requests ignore it and show the trailer's lines.
- **Merges that keep both histories:** `mdtrack git-setup`'s merge driver, which replays the other branch's rounds
  instead of a conflict in the history.

`lint-markdown` reads a trackable file the same way, through `mdtrailer cat`, so the trailer is never linted.

### The prompt

`ws` puts no code in the prompt: its contract with the dotfiles is environment variables only. An activated shell
(`ws activate`, `ws exec`) exports:

| Variable | Value |
| --- | --- |
| `WS_ACTIVE` | The workspace root; what workspace commands read. |
| `WS_ROOT` | The same root, for scripts and `env.sh`. |
| `WS_NAME` | `workspace.name`, what a prompt shows. |

A prompt formats them, for example `robots-sim:plans$`. `ws` leaves `PS1` alone, except once when the shell starts: a
`PS1` that uses neither `WS_NAME` nor `__ws_ps1` gets `(name) ` in front.

## Development

The tool has no build step: `uv tool install --editable` runs the clone as it is. It runs only that way, or through
`bin/ws`: installed as a wheel (`uv pip install` without `--editable`), it has none of its bash commands and no
`ci/`. Its tests are the checks of `ws ci`: the package's specs first (pytest with pytest-describe,
`describe_<subject>` / `it_<does_something>`, from the `test` extra uv puts in the clone's `.venv`), then the
end-to-end jobs. With the links of [Quick start](#quick-start) in place:

```sh
uv run --extra test pytest                     # the unit and integration specs, alone
ci/run --tooling --all                         # every check of this package, without a workspace
ws -C <workspace> ci --all                     # the same plus the checks of one workspace
claude plugin validate --strict plugins/ws     # a plugin, after editing a skill or a hook
plugins/ws/hooks/test-git-gh.sh                # after editing the git hook
lint-markdown README.md doc                    # the documents
```

Run from a clone, the checks test that clone (`WS_TOOL`, the folder they run from) against the workspaces in
`$WS_HOME` ([How it works](doc/architecture.md#two-folders-the-tool-and-the-workspaces)).

## Docs

- [Changelog](CHANGELOG.rst)
- [Architecture](doc/architecture.md): how the command, the checks and the plugins fit together.
- [Claude Code in the workspaces](doc/claude-code.md): sessions, entrypoints and forks, peers, plugins, hooks.
- [claude-metrics](doc/claude-metrics.md): the record of the sessions, its tables and datasets.
- [Workspace content](doc/workspace-content.md): how issues, plans, ADRs and PR drafts are written.
- [Decision records](doc/adr/README.md)
- [Scripts](scripts/README.md) and [ci](ci/README.md)
