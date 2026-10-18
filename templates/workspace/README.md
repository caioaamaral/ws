# {{name}}

{{#autoproj,unreal-dev}}
`{{name}}` is a workspace of the group `{{group}}`, of kind `{{kind}}`. Its buildconf is
<{{buildconf}}> (branch `{{branch}}`). It is one of the workspaces under `~/ws`, which share the `ws` command and
the Claude Code setup described in the [tooling README](../../README.md).
{{/autoproj,unreal-dev}}
{{#packages}}
`{{name}}` is a workspace of the group `{{group}}`, of kind `{{kind}}`: packages in `src/<package>/`, each its own
git repository, with no shared build or environment. It is one of the workspaces under `~/ws`, which share the `ws`
command and the Claude Code setup described in the [tooling README](../../README.md).
{{/packages}}

## Contents

- [Set it up from zero](#set-it-up-from-zero)
- [Keep it current](#keep-it-current)
- [Work in it](#work-in-it)
- [Folders](#folders)
- [Links](#links)

## Set it up from zero

{{#autoproj,unreal-dev}}
```sh
ws new {{group}}/{{name}} --kind {{kind}} --buildconf {{buildconf}} --branch {{branch}}
```

creates this folder from the template `workspace/` (the one `ws setup` installed) and prints the bootstrap commands,
to run by hand:

{{/autoproj,unreal-dev}}
{{#packages}}
```sh
ws new {{group}}/{{name}} --kind packages
```

creates this folder from the template `workspace/` (the one `ws setup` installed). There is nothing to bootstrap:
no buildconf, no `env.sh`. Each package in `src/<package>/` is a git repository that builds on its own, as its
README says; clone one there, or scaffold it with the workspace's own scripts.
{{/packages}}
{{#autoproj}}
```sh
cd ~/ws/{{group}}/{{name}}
wget https://raw.githubusercontent.com/rock-core/autoproj/master/bin/autoproj_bootstrap
ruby autoproj_bootstrap git {{buildconf}} branch={{branch}}
. env.sh
aup                      # import the package sets, the packages and their osdeps
amake                    # build everything
```

autoproj writes `env.sh` itself; the buildconf is not changed for `ws`.
{{/autoproj}}
{{#unreal-dev}}
```sh
cd ~/ws/{{group}}/{{name}}
git clone -b {{branch}} {{buildconf}}
UNREAL_ENGINE_DIR=/opt/UnrealEngine/current ./{{buildconf_dir}}/bootstrap.sh --skip-deps --workspace-dir ~/ws/{{group}}/{{name}}
unreal-dev vcs import    # the project and its plugins, under src/
unreal-dev build
```

The engine is installed once per machine in `/opt/UnrealEngine/<version>`, with `/opt/UnrealEngine/current`
pointing at the one in use. `unreal-dev` keeps its settings per user (`~/.config/unreal-dev/`). `env.sh` here only
exports `WS_ROOT`.
{{/unreal-dev}}

## Keep it current

{{#autoproj}}
`aup` (from the workspace root, in an activated shell) updates the buildconf, the package sets, every package and the
osdeps, and regenerates `env.sh`.
{{/autoproj}}
{{#unreal-dev}}
`git -C {{buildconf_dir}} pull --ff-only` updates the buildconf; `unreal-dev vcs update <group>` the sources (the
group can be kept in `.ws/config`: `ws config unreal-dev.sources :<group>:`).
{{/unreal-dev}}
{{#packages}}
Each package is updated on its own (`git -C src/<package> pull`); nothing is shared to update.
{{/packages}}

```sh
{{#autoproj,unreal-dev}}
ws housekeeping          # checks the layout (packages/, indexes, COLCON_IGNORE...); --check only reports
{{/autoproj,unreal-dev}}
{{#packages}}
ws housekeeping          # checks the layout (packages/, indexes, links...); --check only reports
{{/packages}}
```

## Work in it

```sh
{{#autoproj,unreal-dev}}
ws activate {{name}}     # a shell in the workspace, with its environment; leave it with exit (or deactivate)
{{/autoproj,unreal-dev}}
{{#packages}}
ws activate {{name}}     # a shell in the workspace (WS_NAME, WS_ROOT); leave it with exit (or deactivate)
{{/packages}}
wcd [<folder>]           # in that shell: cd to the workspace root, or a folder in it
ws manifest add <name>   # show a package in packages/ (ws manifest available lists them)
ws config --list         # the workspace's settings (.ws/config)
ws ci                    # the checks of the workspace and the tooling (~/ws/ci)
```

`ws -C {{name}} <command>` runs a workspace command without activating it.

{{#autoproj}}
Inside it: `amake <package>` builds a package, `aup <package>` updates one. Packages live in `src/<package>/`, each
its own git repository.
{{/autoproj}}
{{#unreal-dev}}
Inside it: `unreal-dev build`, `unreal-dev vcs import`, `unreal-dev --help` for the rest. The engine is
`/opt/UnrealEngine/current`; the project and its plugins live in `src/`, each its own git repository.
{{/unreal-dev}}
{{#packages}}
Inside it: each package builds and tests on its own, as its README says; there is no workspace environment to load.
Packages live in `src/<package>/`, each its own git repository.
{{/packages}}

Claude Code sessions start in this folder: `ws -C {{name}} claude list`, `ws -C {{name}} claude fork <entrypoint> <topic>`
([how sessions work](../../doc/claude-code.md)).

## Folders

| Folder | Holds |
| --- | --- |
{{#autoproj}}
| `autoproj/`, `src/`, `env.sh` | The buildconf, the packages, the environment (written by autoproj) |
{{/autoproj}}
{{#unreal-dev}}
| `{{buildconf_dir}}/`, `src/`, `env.sh` | The buildconf, the project and its plugins, the environment |
{{/unreal-dev}}
{{#packages}}
| `src/` | The packages, each its own git repository |
{{/packages}}
| `.ws/config`, `.ws/manifest` | Name, kind and group (`ws config`); the packages shown in `packages/` (`ws manifest`) |
| `packages/` | Links to the chosen packages, generated from `.ws/manifest` (`ws manifest sync`) |
| `CLAUDE.md`, `.claude/` | Instructions, rules, handoffs and sessions of Claude Code ([.claude/README.md](.claude/README.md)) |
| `plans/<package>/` | One markdown file per plan, figures in `images/` |
| `docs/adr/`, `docs/adr/<package>/` | Decisions (ADRs): the workspace's ([index](docs/adr/README.md)), and each package's |
| `repports/<package>/<report>/` | Investigations, each with a `README.md` and a `run.sh` |
| `issues/<package>/` | Issues not filed yet, one file each, a `README.md` index |
| `prs/<package>/` | Pull request drafts, one per branch |
| `scratchpads/<package>/` | Scratch tests, figure scripts, backups |
| `archived/` | Retired material |
{{#autoproj,unreal-dev}}

The workspace folders carry a `COLCON_IGNORE`, so colcon does not pick up copies as packages.
{{/autoproj,unreal-dev}}

## Links

- [Tooling README](../../README.md): the `ws` command, groups, what lives in `~/ws`.
- [Claude Code in the workspaces](../../doc/claude-code.md): sessions, plugins, hooks.
- [docs/adr/](docs/adr/README.md): this workspace's decisions.
