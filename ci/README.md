# ws ci: the checks of a workspace and the tooling

Checks to run after changing a workspace's setup or the shared tooling: `CLAUDE.md`, `.ws/`, `.claude/` (settings,
rules, session registry), the plugins and their hooks, the `ws` CLI and its completion, the scripts, the reports. It works
like a CI workflow run on your machine: a list of jobs, a file saying which paths trigger which jobs, and a runner
that picks the jobs affected by what changed. Packages under `src/` have their own tests (skill `autoproj:test`); a
workspace runs them as its own jobs when its triggers name the package (see [The trigger file](#the-trigger-file)).

## Run it

```sh
ws ci                    # jobs affected by files changed since the last passing run
ws ci --all              # every job
ws ci rules hooks        # these jobs
ws ci --list             # the workspace under test, the trigger table and the jobs
ws ci --live             # also the jobs that call Claude (haiku, a few cents)
ws -C robots-ue ci       # another workspace than the active one (or: ws ci -C robots-ue)
ws ci --tooling --all    # the ws package alone, without a workspace
```

`ws ci` runs [`run`](run); `ci/run` takes the same options without the CLI, but reads only its own jobs and the
workspace's, since the instance's layer comes from `ws ci` (see [The layers](#the-layers)). `--since <file>` compares
against a file of your choosing instead of the last pass (a relative path is read from the current folder).

It checks one workspace at a time, plus the ws package it runs from, with the jobs of three layers (below). The workspace is resolved like every workspace command
of `ws`: `-C <name|path>`, else the active one (`WS_ACTIVE`, exported by `ws activate`), else `$CLAUDE_PROJECT_DIR`
when it holds a `.ws/config` (a Claude Code session); with none, `ws ci` fails and says so. `--tooling` checks
the package without a workspace: only the `~ws/` lines of the triggers count, and the jobs marked `# scope: workspace` are
skipped.

"Changed" means newer than the stamp `~/.local/state/ws/ci/<workspace name>` (`tooling` for `--tooling`), written only when every selected job
passes, so a failure is retried next time, and with the time the run started, so a file edited while a job runs counts
next time. Running named jobs never writes it. Without a stamp, everything runs.
`archived/`, `scratchpads/`, build folders, a report's `sandbox/` and `results/`, and `metrics/raw/` and
`metrics/derived/` (data, such as `claude-metrics`' copies of documents) never count as changed, nor
does `src/`, except a package that a `src/<package>/...` line of the triggers names (see
[The trigger file](#the-trigger-file)).
A selection the runner cannot list is a failure, never an empty run that "passed".

## The layers

The jobs and trigger lines come from up to three `ci/` folders, each holding `jobs/*.sh` and a `triggers` file, read
from the most general to the most specific:

1. **The tool's:** this folder, the jobs that test `ws` itself.
2. **The instance's:** `~/ws/ci/` (`<instance>/ci/`), for the workspace the instance lists in its `.ws/config`
   (`[workspace "<name>"] path`). Its jobs check what only the instance has, such as its links to every workspace.
   An isolated workspace (`workspace.isolated = true`) and one the instance does not list have no instance layer.
3. **The workspace's own:** `<workspace>/ci/`, its packages' builds and tests run its way. On the instance, its
   `ci/` is this layer, read once.

A job of the same name in a later layer replaces the earlier one, so a workspace can override a job of the tool or
of the instance. A `ci/` reached through a link is never a layer: the instance once linked `~/ws/ci` into this package,
and a `ci/` linked into a package belongs to that package. `ws ci --list` prints the layers first (`layer: <folder>`),
and `--tooling` reads only the tool's.

`ws ci` finds the layers and hands them to the runner in `WS_CI_LAYERS`, separated by `:`; the runner gives them to
the jobs as `CI_LAYERS`, so that a runner a job starts in a sandbox does not inherit them. The search is Python
(`lib/ws/commands/ci.py`), where the port of the runner will need it, rather than one more bash function of
`common.sh`.

The instance's `ci/` also holds a link to each workspace's `ci/`, at the workspace's path (`~/ws/ci/robots/robots-sim`),
made by `ws housekeeping` from the instance's `[link "ci"]` section, so all the checks can be read from one folder. A
workspace whose path is `jobs` or `triggers`, or below one, would clash with the instance's own entries, which the
section's `keep = jobs triggers` names: the step reports it and makes no link, whether the instance has its own entry
yet or not.

An instance set up before the layers has `~/ws/ci` as a link into this package, which is never a layer, and
`ws housekeeping` reports every workspace's `ci/` link as blocked by it. To move it over: remove the link
(`rm ~/ws/ci`), make the folder with the instance's own `jobs/` and `triggers` (either may be empty), add the
`[link "ci"]` section and the `ci/` lines of `.gitignore` from the instance template
(`templates/instance/.ws/config.template` and `.gitignore.template`), then run `ws -C <instance> housekeeping`.

## Read a failure

```text
workspace: /home/me/ws/robots/robots-sim (robots-sim)
== markdown
   ../README.md:40: missing file: ci/README.md
   lint-markdown: 47 file(s), 1 problem(s)
   FAILED
== rules
   5 rules checked
   ok

failed: markdown
```

Each job prints `== <job>`, its details indented, then `ok` or `FAILED`; the last line lists the failed jobs. Fix
what the details say, then rerun that job alone (`ws ci markdown`) until it passes, and finish with a plain
`ws ci` so the stamp moves. A job that needs a file that does not exist says `missing <path>`.

## Jobs

| Job | Triggered by | Checks |
| --- | --- | --- |
| `unit` | `~ws/lib/ws/`, `~ws/bin/`, `~ws/tests/`, `pyproject.toml` | the package's unit specs (`tests/unit`, pytest with pytest-describe, from the `test` extra uv keeps in the checkout's `.venv`): config files, workspaces and their search, roles and templates, the console, the CLI's options; runs first |
| `integration` | the same | the integration specs (`tests/integration`): the ported commands end to end through `ws.cli.main` on a made-up instance, against the outputs recorded before the port; the config parser against `git config -f` itself; runs second |
| `smoke` | `--all` or by name | the checkout's `ws` on this machine's own `~/ws`, read-only: `ws ls`, each workspace's root, `ws claude list --json`, `ws claude peers --hook` within 0.08 s; skipped without `~/ws` |
| `markdown` | any `.md`, `~ws/scripts/linters/` | links, anchors, structure; an empty file or one holding only frontmatter fails (the linter tested on both first); mermaid diagrams when the Mermaid CLI is installed |
| `doc-links` | any `.md`, `.ws/`, `~ws/scripts/linters/`, the job | the links of every document of the workspace (`scripts/linters/doc-links.py`): every `.md` below it and every row of mdquill's tables (`mdquill ls --json`; the tables read directly without it, and a scope it does not read), nested workspaces and the ignore list left out (`src/`, `scratchpads/`, `archived/`, `templates/`, `metrics/raw/`, run output, the `[source]` clone, and `[lint "links"] ignore`); a link that leads nowhere, a missing file or anchor, a document nothing can read; a linked document checked once, where it leads; a whiteboard only for its links that lead nowhere; first on a scratch instance, then on the workspace under test |
| `claude-md` | `CLAUDE.md`, the plugins | every skill a `CLAUDE.md` names exists |
| `settings` | `.claude/settings.json`, hooks | valid JSON; hook commands of the settings and of the `ws` plugin's `hooks.json` exist and are executable; no allow rule with a wildcard before the rest of the command |
| `hooks` | hooks, `.claude/settings.json` | the hooks of the `ws` plugin (and of `.claude/hooks/` if any) compile; their `test-*.sh` pass |
| `plugins` | the plugins | `claude plugin validate --strict` on the marketplace and each plugin; the skills' shell scripts parse |
| `rules` | `.claude/rules/`, `src/` (packages added, removed, renamed) | every `src/` path of a rule matches a file; rules under ~150 lines (autoproj workspaces only; not with `--tooling`) |
| `cli` | `~ws/bin/`, `~ws/lib/ws/`, `.claude/sessions.json`, `.ws/` | commands compile and answer, `help` in and out of a workspace; the removed commands' messages; `-C`; `activate` (a shell driven on its stdin: `env.sh`, variables, prompt, `wcd`, `deactivate`, switching), `exec`, `config` (with the computed `workspace.root` and `workspace.active`), `manifest`, `ide`; `ws claude` on a copy of the registry with a fake `claude`: refresh requests, hooks quiet during setups, parallel refresh, the fork notice, session names from `.ws/config` |
| `relocate` | `~ws/lib/ws/claude/*` | `ws claude relocate` (`--dry-run`, `--rename-sessions`, merge into an existing project folder, a new root inside the old one, a second run) and `ws claude rename`, on a fake `HOME` with made-up transcripts |
| `peers` | `~ws/lib/ws/`, `.claude/sessions.json` | session bounds and peers in a sandbox with faked running sessions; `ws claude scope` and `fork --handoff` |
| `sessions` | `~ws/lib/ws/`, the hooks, `.claude/sessions.json` | in a sandbox `HOME` with made-up transcripts and running-session files: `ws claude list --json` (its fields, the live state, `--all` without a workspace); `ws claude request` (the file, `--list`, `--done`, `--decline`, `--back`, concurrent `--take`, the `SessionStart` hook, pruning, a fork whose goal is done told to take or decline, with the reason to give); `fork --prompt`, `--print`; handoffs asked from inside a session (`ws claude handoff`) and `rm` of a fork never started |
| `completion` | `~ws/bin/`, `~ws/lib/ws/` | real TAB presses in an interactive bash that loads the completion file the way bash-completion does ([lib/tab.py](lib/tab.py)): outside a workspace only the commands that run anywhere, with `WS_ACTIVE` all of them and the workspace's data |
| `scripts` | `~ws/scripts/`, `~ws/bin/` | the scripts parse, answer `--help` and are in `scripts/README.md`; `ws bootstrap` in a sandbox `HOME` links `ws`, the completion and `lint-markdown`, `lint-mermaid`, `render-mermaid`, and a second run changes nothing |
| `housekeeping` | `~ws/lib/ws/commands/housekeeping.py`, `.ws/` | `ws housekeeping` on a sandbox workspace: `--check` finds the problems and changes nothing, a plain run syncs `packages/` and creates the `COLCON_IGNORE` files, then `--check` passes; the closed requests past the kept days deleted, the open and recent ones kept |
| `links` | `~ws/lib/ws/lib/links.py`, `~ws/lib/ws/commands/housekeeping.py`, `~ws/templates/`, `.ws/` | the instance's links on a scratch instance with made-up workspaces: no `[link]` section, no links; the template's sections, a workspace's `ci/` linked beside the instance's own `jobs/` and a workspace at the path `jobs` reported; `--check` changing nothing; the links relative, a group's folder plain; a folder in the way kept and said in the workspace's run; bad sections and workspace paths skipped; a stale link reported, never removed; reports one and two levels down; `packages:` both ways and `additionalDirectories` (mode and link kept, the user's entries never removed, a malformed file reported) |
| `reports` | scripts under `repports/` | the report scripts parse (running them costs money or a build: by hand) |
| `workspace` | `~ws/lib/ws/commands/workspace.py`, `~ws/templates/` | `ws workspace new` from the built-in templates, copied into a temporary data folder as `ws bootstrap` installs them: an instance (its roles, a repository), then a workspace of each kind in it: the kind's files (`.ws/config` and `.ws/manifest`, no `.ws.conf`), placeholders filled, the terminal profile runs `ws activate`, a repository whose `.gitignore` tracks the workspace-only files (no `src/`, `build/`, `scratchpads/`, `sessions.json`), `[source]`, listed in the instance, the allow rule written; names, groups and kinds refused, `--url` and the `gh` commands, no group, `--dry-run`, `ws new` removed |
| `package` | `~ws/lib/ws/commands/package.py`, `~ws/lib/ws/commands/manifest.py`, `~ws/templates/` | `ws package new` in a sandbox `packages` workspace: the built-in `package/` (placeholders filled, `.gitignore`), a repository with nothing committed, `packages/` and the manifest, the VS Code file; the workspace's own `templates/package/` wins; refused in an autoproj workspace, for a name that exists, outside a workspace; `--dry-run` |
| `bootstrap` | `~ws/lib/ws/commands/bootstrap.py`, `~ws/bin/`, `~ws/templates/` | `ws bootstrap` on fake `HOME`s with local bare repositories: the machine only; an instance cloned on a new machine with every workspace it lists and an autoproj `[source]`, the same tree as the first machine minus the packages and what each repository ignores, the build steps and the packages to clone printed, nothing cloned on a second run; a workspace's URL alone into `~/ws/<group>/<name>`; a URL with no workspace refused; the allow rules and the OpenTelemetry variables added to each workspace found, once, the rules and values already there kept; the `claude-metrics` link |
| `status` | `~ws/lib/ws/commands/status.py` | `ws status` on a sandbox instance: no commit, not tracked, no remote, clean once pushed, a commit not pushed; on the instance, a listed workspace, one missing, one not listed and not a repository |
| `templates` | `~ws/bin/`, `~ws/lib/ws/common.sh`, `~ws/lib/ws/commands/workspace.py`, `~ws/templates/` | `ws bootstrap` in a sandbox `HOME` installs the built-in templates into `~/.local/share/ws/templates` (then `ok`, stale files replaced, a note while `~/ws/templates` links into the package); the role and template lookup (`lookup.scope`, `lookup.order`, a role's `final`, `workspace.isolated`); `ws workspace new` takes the instance's `workspace/` over the built-in; the real instance's roles are well formed |
| `document` | `~ws/lib/ws/documents/`, `~ws/lib/ws/commands/document.py`, `~ws/bin/`, `~ws/scripts/linters/` | `ws document` in a sandbox `WS_HOME`, with fake `mdquill`, `mdtrack` and `mdtrailer`: `write` (a report folder from its template as a `check`, an issue numbered in turn, the refusals: a `--kind` that does not extend the role's, a missing kind, an existing document, no `--package`, no `mdquill`), the setup of mdquill's `[lookup] dirs` and of the guards (plan and report guarded, issue and adr open, a second run quiet); `mv` of a folder and of a file to a trackable file (links rewritten, code and packages left alone, `git mv`, `mdtrack init`, the refusals), `lint-markdown` through `mdtrailer cat`, the git setup `ws bootstrap` runs, once, packages excluded |
| `claude-metrics` | `~ws/bin/claude-metrics`, `~ws/lib/claude_metrics/`, `~ws/lib/ws/common.sh`, `~ws/plugins/ws/hooks/` | the tests of `claude-metrics` on a fixture, a small `raw/` made by hand: a reply counted once, a fork's own part (from the `ws` event, else from the registry), a turn's sums, queued messages, compactions, eval runs kept apart, two builds giving the same tables, the timeline, the datasets, the plan's usage (the fit from whole-point readings, each session's share, inherited replies left out), the hook (no prompt text, the status cache recorded when it changed), the copies, the receiver dropping the account's ids; the `ws` plugin's hook on its 10 events, as Claude Code runs it: silent on stdout, exit 0, under a second, with no `metrics/` yet, with one that cannot be written, and outside a workspace (nothing written) |
| `self` | `ci/` | the pipeline's scripts parse; every job named in `triggers` exists; the runner, in a sandbox, hands a change list of over 128 KiB to its jobs, a report's sandbox and results left out; a workspace's own trigger lines fire, `src/<package>/*` on a change in the package (not on its build or ignored files, nor through the tool's lines) and on a deleted one, a file edited during a run counts at the next, a relative `--since` is read from the caller's folder, and `--tooling` reads only the tool's `~ws/` lines; the layers `ws ci` finds on a scratch instance (the tool's, the listing instance's, the workspace's own; none for an isolated or unlisted workspace, a linked `ci/` none), a job of the same name taken from the most specific layer, the instance's lines never matching a file of another workspace's `src/` |
| `live` | `--live` only | in a workbench: no allow-rule warning at start; `git -C src/<package> status` runs without a prompt |

## The trigger file

[`triggers`](triggers) is the `on: paths:` of the pipeline, one line per glob:

```text
.claude/rules/*             rules
~ws/lib/ws/*                cli completion peers
```

A glob is a bash pattern (`*` also matches `/`). Without a prefix it is relative to the workspace under test; with
`~ws/` it is relative to the ws package (`WS_TOOL`). A changed file runs every job of every line it matches. Lines starting with `#` are
comments.

A workspace adds its own lines in `<workspace>/ci/triggers`, and the instance in `<instance>/ci/triggers`, in the
same format, paths relative to the workspace under test; `ws ci --list` shows them after the tool's, layer by layer,
and `--tooling` reads none of them. A workspace's own lines are how it runs a package's checks on the package's own
changes, and the only lines that do: a file under `src/` never matches a line of the tool's, nor of the instance's
when the workspace is another one, so the tool's `*.md  markdown` does not lint every document when a package's README changes.

```text
src/renderer/*              renderer
```

The runner skips `src/` as a whole, so it searches only the folders such lines name: a line's path up to its first
pattern character (`src/cat/renderer/*` searches `src/cat/renderer`, not the rest of `src/cat`), or, with a pattern
in the first place, each package it matches (`src/*` searches them all, `src/@(renderer|viewer)/*` those two).

A package's file counts as changed when it is newer than the stamp, like the others, rather than by its git history:
an edit not committed yet, a commit and a checkout all count, and a file left uncommitted does not run the job again
at every run. A file moved or deleted leaves nothing newer behind, so the runner also keeps the list of the package
files of the last passing run next to the stamp (`<stamp>.files`) and counts the files gone since and those new;
with `--since`, only the newer files count. Its `.git`, `out`, `node_modules`, `__pycache__`, `build/`, `install/`
and what its git ignores never count, so building a package is not a change of it.

## Add a job

1. Write `jobs/<name>.sh` and make it executable. It gets `WS_ROOT` (the workspace; also as `WS_TARGET`, so `ws` commands act on it),
   `WS_HOME` (where the workspaces are, `~/ws`), `WS_TOOL` (the ws package), `CI_DIR` (this folder) and `CHANGED_FILES_FILE`, a file
   with one changed path per line, `~ws/` for tooling files, empty for `--all` or named jobs (a file, since a long list
   in the environment would stop every command the runner starts). It prints details indented by three spaces and exits non-zero on failure. When
   it needs a file that may not exist, it checks first and prints `missing <path>`.
2. If it only makes sense for one kind of workspace, a line among its first five says so: `# kind: autoproj`. The
   runner skips it for other kinds (`workspace.kind` of `.ws/config`). A job that needs a workspace at all says
   `# scope: workspace`, and `--tooling` skips it; the others get an empty `WS_ROOT` with `--tooling` and check
   only the package.
3. Add its lines to `triggers`.
4. Run `ws ci self <name>`.

A workspace adds its own jobs in `<workspace>/ci/jobs/<name>.sh`, and their lines in `<workspace>/ci/triggers`; the
instance in `<instance>/ci/jobs/` and `<instance>/ci/triggers`. They run next to the tool's and replace a job of the
same name from an earlier layer (see [The layers](#the-layers)), so give a new job a name of its own.

Helpers live in `lib/`: [fake-claude](lib/fake-claude) stands in for the `claude` CLI in sandboxes, and
[tab.py](lib/tab.py) drives bash completion on a pseudo-terminal.
