# Workspace content: issues, plans, ADRs, PR drafts

How the documents of every workspace under `~/ws` are written, so a person, a Claude session and a viewer such as
atlas read them the same way. Adopted 2026-10-06. `ws housekeeping` and the skills of the `ws` plugin follow these
formats.

## Issues: `issues/<package>/NNNN-<slug>.md`, one file per issue

```markdown
---
kind: docs          # bug | build | behaviour | feature | docs
priority: high      # high | medium | low
found: 2026-10-05   # date the issue was found
---

# <Title: what is wrong, one line>

<Where (file:line, command), why it matters, suggested fix. Relative markdown links in the body.>
```

- `NNNN`: 4 digits, numbered per package from 0001; an existing numbered entry keeps its number (entry 3 -> 0003).
- `<slug>`: the title in lowercase, words joined by dashes, short.
- `issues/<package>/README.md` is a MOC (map of content): a short intro (the tracker link, what state the issues were
  written against, "filing or fixing an issue archives it", see [Done documents are archived](#done-documents-are-archived))
  and one index table:

  ```markdown
  | # | Issue | Kind | Priority |
  | --- | --- | --- | --- |
  | [0001](0001-<slug>.md) | <Title> | docs | high |
  ```

## Plans: `plans/<package>/<plan>.md`, one file per plan, figures in `plans/<package>/images/`

Frontmatter `status: draft | in progress | implemented` and `decisions:` (the plan's ADRs, as path wikilinks:
`decisions: ["[[docs/adr/<package>/0001-<title>]]"]`). No ADR table or ADR list in the body.

A plan that outgrows one file becomes a folder, `plans/<package>/<plan>/`. Its `README.md` is the plan and shows
the folder's layout (a `text` tree, one comment per entry), so a reader knows what each part is without opening it.
Each subfolder has its own `README.md`: what it holds, which part of the plan it serves, how to run what it holds,
and whether it is still needed. A subfolder whose name and one-line entry in the tree say it all (`images/`) can
skip it.

## ADRs: `docs/adr/<package>/NNNN-<title>.md`, `docs/adr/NNNN-<title>.md`

Frontmatter `status` (e.g. proposed | accepted | superseded) and `date`; a `README.md` MOC per folder.

## PR drafts: `prs/<package>/<branch>.md`, only once the plan is implemented

Frontmatter `branch`, `plan: "[[plans/<package>/<plan>]]"`, optionally `depends on`. Body: a short summary; details
stay in the plan, never copied.

## Posting a PR ends its plan

A plan exists only while its feature is designed or built; a new feature starts a new plan. When the PR is posted on
GitHub:

1. Move what must outlive the PR into the package (its `docs/`, its README) or into the PR description. Work the PR
   leaves out (postponed parts) moves into a new plan for the branch that will do it. The ADRs listed in the plan's
   `decisions` stay with the package.
2. Archive the PR draft and the plan, with the figures in `plans/<package>/images/` that only it uses (see
   [Done documents are archived](#done-documents-are-archived)); their row in `archived/README.md` says "posted as
   <PR link>".
3. Follow the posted PR with `gh` (`gh pr list`, `gh pr view`); it is not tracked here.

## Done documents are archived

A document of a workspace that is done is never deleted (the user, 2026-10-15): plans, PR drafts, issues, reports,
handoffs and every other kind. It moves to the workspace's `archived/`, so the record of how something was decided
stays readable and its links can be followed:

1. **Move it under the path it had:** `plans/<package>/<plan>/` goes to `archived/plans/<package>/<plan>/`,
   `issues/<package>/NNNN-<slug>.md` to `archived/issues/<package>/`, `.claude/handoffs/<name>.md` to
   `archived/.claude/handoffs/`. A plan or report folder moves whole, so links inside it keep working; relative links
   out of it and links to it from active documents are repointed.
2. **Take it out of its active index:** its rows in `<kind>/<package>/README.md` and `<kind>/README.md` (or
   `.claude/handoffs/README.md`).
3. **Add one row to `archived/README.md`,** a single table in date order, `Document | Kind | Retired | Why`: the
   link and title, the kind, the date, and why it was retired, with the evidence: "posted as <PR link>", "filed as
   <issue link>", "fixed in <commit>", "goal of <session> done".

This replaces every step that deleted a document: filing or fixing an issue, posting a PR, a session reaching its
goal (`ws claude scope --done` archives its handoff and adds the row itself). A document deleted by mistake is
recovered (from git, a backup or the session's transcript) and archived the same way.

So an implemented plan with no PR draft means the draft is not written yet.

## Kind indexes: `issues/README.md`, `prs/README.md`, `plans/README.md`, `docs/adr/README.md`

Each kind folder has a top-level `README.md` (atlas shows it as "Index"): the workspace-wide map of content for that
kind, above the per-package indexes (`issues/<package>/README.md`, `docs/adr/<package>/README.md`), which stay as
they are. A one-line intro, then one table linking every file of the kind across the packages, grouped by package:

| Index | Columns |
| --- | --- |
| `issues/README.md` | Package (linking the package's `README.md`) \| # \| Issue (linking its file) \| Priority |
| `prs/README.md` | Package \| Branch (linking the draft) \| Plan \| Depends on |
| `plans/README.md` | Package \| Plan (linking it) \| Status \| PR draft |
| `docs/adr/README.md` | Scope (`workspace` or the package) \| ADR (linking it) \| Decision \| Status |

Upkeep: whoever adds, files or removes a document updates its row in both the package index and the kind index
(atlas does it on its own creates and deletes).

## Links

Relative markdown links in bodies. In frontmatter, Obsidian wikilinks with the path from the workspace root whenever a
basename is ambiguous (`[[plans/laser-panel/laser_panel_plan]]`, without `.md`).
