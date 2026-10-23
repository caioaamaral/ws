# {{name}} workspace

{{#autoproj}}
Autoproj workspace `{{name}}` {{of_group}}, from the buildconf {{buildconf}} (branch `{{branch}}`). Build a
package in an activated shell (`ws activate {{name}}`) with `amake <package>`; update with `aup`.
Packages live in `src/<package>/`, each its own git repository; everything else here is workspace-only and never goes
into a package repository.
{{/autoproj}}
{{#unreal-dev}}
Unreal Engine workspace `{{name}}` {{of_group}}, managed by `unreal-dev` from the buildconf
`{{buildconf_dir}}/` ({{buildconf}}, branch `{{branch}}`). The engine is `/opt/UnrealEngine/current`. Build with
`unreal-dev build`, import sources with `unreal-dev vcs import` (`ws activate {{name}}` first). The project and its
plugins live in `src/`, each its own git repository; everything else here is workspace-only and never goes into
those repositories.
{{/unreal-dev}}
{{#packages}}
Packages workspace `{{name}}` {{of_group}}: each package lives in `src/<package>/`, its own git
repository, and builds on its own (its README says how). There is no shared build or environment: no buildconf, no
`env.sh`; `ws activate {{name}}` only sets `WS_NAME` and `WS_ROOT` and gives `wcd`. Everything else here is
workspace-only and never goes into a package repository.
{{/packages}}

[README.md](README.md) is the overview for people. The tooling (`ws`, plugins, hooks) lives in `~/ws`
([its README]({{home}}/README.md)).

## Layout

Per-package folders use the package name with dashes:

- `plans/<package>/`: one markdown file per plan (`<plan>.md`, frontmatter `status`, `decisions`), figures in
  `images/`; no `doc/` subfolder, no ADRs.
- `docs/adr/`: this workspace's ADRs; a package's in `docs/adr/<package>/` (`NNNN-<title>.md`, frontmatter
  `status`, `date`; a `README.md` index per folder).
- `repports/<package>/<report>/`: investigations, each with a README.md, a run.sh and what it needs to reproduce (the
  spelling is intentional). A figure its README shows is copied into its `images/`: `results/` holds the runs' output,
  and the workspace's repository ignores the images there.
- `issues/<package>/`: issues not filed yet, one file per issue (`NNNN-<slug>.md`, frontmatter `kind`,
  `priority`, `found`) and a `README.md` index; filing or fixing one archives it (below).
- `prs/<package>/<branch>.md`: pull request drafts, once the plan is implemented (frontmatter `branch`, `plan`).
- `scratchpads/<package>/`: scratch tests, figure scripts, backups. Use it instead of /tmp.
- `archived/`: done documents (plans whose PR is posted, PR drafts, issues filed or fixed, handoffs, reports),
  never deleted: each moves there at the path it had, leaves its index, and gets a row in `archived/README.md`.
- How these documents are written: `~/ws/doc/workspace-content.md`.
- `.ws/`: `config` (name, kind, group: `ws config`) and `manifest` (the packages linked in `packages/`:
  `ws manifest`). `ws housekeeping` checks the layout.
- `.claude/`: `rules/` (one per package, loaded by `paths:`), `handoffs/` (briefs that start a new session;
  `ws claude scope --done` archives one once its goal is done), `sessions.json` (entrypoint and fork registry, written by `ws claude`).

{{#autoproj,unreal-dev}}
These folders carry a COLCON_IGNORE. Plans, reports, issues and ADRs cross-link each other with relative links to the
relevant sections.
{{/autoproj,unreal-dev}}
{{#packages}}
Plans, reports, issues and ADRs cross-link each other with relative links to the relevant sections.
{{/packages}}

## Sessions

Every session starts in this folder and is a fork of an entrypoint (`ws claude list`). Names follow
`<workspace>[/<package>][:<topic>]`: entrypoints `{{name}}` and `{{name}}/<package>`, forks `{{name}}:<topic>` and
`{{name}}/<package>:<topic>`. Entrypoints are never worked in. Durable knowledge does not live in a session:

- Workspace-wide facts and conventions: this file.
- Package context (fixed facts, architecture map, pitfalls, where to look): `.claude/rules/<package>.md`. Branch,
  PR and commit state are not written down: read them from git and `gh`. When a task changes a package's lasting
  facts, update its rule before finishing (skill `ws:wrap-up`).
- Procedures: skills of the `ws` marketplace: `ws:wrap-up`, `ws:amend`, `ws:pr-review`, `ws:presentation`,
  `ws:bench`, `linter:markdown`, `linter:mermaid`.
{{#autoproj}}
  And `autoproj:build`, `autoproj:test`, `autoproj:import`: a user-level plugin from the dotfiles.
{{/autoproj}}
- The user's preferences and corrections: memory.

## Diagrams

Check every mermaid diagram before committing it: `lint-mermaid <file>`; render it with
`render-mermaid --out <scratchpad> <file>:<line>` and look at the PNG to check the layout.
