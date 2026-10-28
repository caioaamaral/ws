# Workspace content: the roles of documents

`ws` knows the roles a document can play in a set of workspaces (a plan, a report, an issue, a handoff, a PR draft)
and where each one goes; it does not know what any of them holds. What a plan or a report holds is a **kind**,
defined by the instance (`~/ws`) or by a workspace, and written into the file by
[mdquill](https://github.com/caioaamaral/mdquill). This guide says what a role is, how an instance defines the kinds
of its roles, what the `ws` plugin's skill for each role adds, and how a document ends. It describes no document
format: each instance chooses its own.

## Contents

- [Roles](#roles)
- [Kinds: what an instance defines](#kinds-what-an-instance-defines)
- [A role with no kind has no skill](#a-role-with-no-kind-has-no-skill)
- [A workspace with no instance around it](#a-workspace-with-no-instance-around-it)
- [The skill of each role](#the-skill-of-each-role)
- [Indexes](#indexes)
- [Reports](#reports-repportspackagereport-or-one-file-in-the-instances-reports-or-a-whiteboard)
- [Posting a PR ends its plan](#posting-a-pr-ends-its-plan)
- [Done documents are archived](#done-documents-are-archived)

## Roles

A role is a section of the instance's `~/ws/.ws/config`, so another instance places its documents otherwise. A
workspace may add roles, or replace a role's keys, in its own `.ws/config`, unless the role is `final`:

```ini
[role "report"]
    path = experiments/<package>/<name>/   ; <package>, <name>, <branch>, <number> (next free one, archived/ counted)
    kind = report                          ; the kind mdquill writes the document from
    shape = folder                         ; folder (copied from the template report/) or file
    track = true                           ; a trackable file, <name>.trailer.md, with its history in a trailer
```

`ws document roles` lists the roles of the active workspace, each with its kind and whether a document can be
written from it; `ws document roles <role>` prints one role's fields, its template and the index its documents are
listed in. `ws document write <role> <name>` writes a document where its role says (the
[README](../README.md#writing-and-moving-documents) has the details), and `ws document mv` moves one with every link
to it rewritten.

## Kinds: what an instance defines

A kind is a folder `kinds/<kind>/` in an mdquill **scope**: its `kind.yaml` (the parts in order, the frontmatter
keys, the kind it extends) and its template, with a note under each part on what goes in it. `ws` adds `.ws/mdquill`
to the folder names mdquill looks for (`ws bootstrap`), so three layers hold kinds, the innermost first:

| Scope | Holds |
| --- | --- |
| a workspace's `.ws/mdquill/kinds/` | its own kinds, and its versions of the instance's, for this workspace only |
| the instance's `~/ws/.ws/mdquill/kinds/` | a kind for each role the instance uses beyond the user's own kinds, its versions of those, and kinds of its own |
| the user's `~/.config/mdquill/kinds/` | the kinds every project has, with or without workspaces: a README, an ADR, a PR, an issue |

A kind with the name of one below it replaces it, or names it (`extends: report`) and changes only what it names; a
kind marked `final: true` can be extended, not replaced. A **variant** extends a role's kind, and
`ws document write report grip --kind benchmark` writes one in its role's place. `mdquill kinds` lists the kinds of a
folder and the scope each comes from; `mdquill help kinds` says how to define one.

`ws` holds no kind and ships none. A new instance starts with the user's kinds only, every other role without a kind
until the instance writes one, or copies another instance's kinds into its own `.ws/mdquill/` (`kinds/` and
`guidelines/`), which it then owns.

## A role with no kind has no skill

A role whose kind no scope defines, or whose kind a scope turned off (`mdquill kinds plan off`), writes nothing:
`ws document roles plan` exits 1 with the reason, `ws document write plan` refuses, and the skill `ws:plan` stops
there, so no session writes a plan in a shape nobody chose. The same holds for every kind the files of a folder
role's template name (a plan's work list), and for a machine whose mdquill does not look for `.ws/mdquill` folders,
where the reason says to run `ws bootstrap`. Turning the kind on again (`mdquill kinds plan on`), or defining it,
turns the role back on.

## A workspace with no instance around it

mdquill finds kinds by walking up from the document's folder, so a workspace inside its instance sees the instance's
kinds. A workspace cloned alone, outside any instance, has only the user's kinds and its own: the roles whose kind
the instance defined (a plan, a report, a handoff) are off there. An isolated workspace (`workspace.isolated =
true`) is in the same place, since `ws` reads nothing of the instance for it.

A session that starts in such a workspace is told so by the `ws` plugin's start hook (`ws document --session-hook`),
as it is told when mdquill does not look for `.ws/mdquill` folders at all. Such a workspace gets its kinds back by
sitting inside its instance, or by carrying its own in its `.ws/mdquill/kinds/`.

## The skill of each role

The `ws` plugin has a skill per role, `ws:plan`, `ws:report`, `ws:handoff`, `ws:issue` and `ws:pr`. Each runs
`ws document roles <role>` and stops on its reason, writes with `ws document write`, and adds only what the tool
knows; it never holds a template or the voice a document is written in, which mdquill prints when it writes:

| Skill | Adds |
| --- | --- |
| `ws:plan` | the row in the plans' index, a round per change of a trackable file (`mdtrack commit`) |
| `ws:report` | the variant to write, the run script in phases started under `capsule`, the row in the reports' index |
| `ws:handoff` | the fork that takes it: `ws claude fork <entrypoint> <topic> --handoff <file>` once it is whole |
| `ws:issue` | the rows in the issues' indexes |
| `ws:pr` | the row in the PR drafts' index, and the draft archived once posted |

## Indexes

Each folder a role writes into (`plans/`, `issues/`, `prs/`...) has a `README.md` that lists every document in it,
and a package's folder may have its own (`issues/<package>/README.md`); `ws document roles <role>` names the first as
the role's `index`. Its form is the instance's, as any kind: an instance that defines an index kind says which
columns it has. Whoever adds, files or archives a document updates its rows.

## Reports: `repports/<package>/<report>/`, or one file in the instance's `reports/` or a whiteboard

A report that runs an experiment is a folder, `repports/<package>/<report>/` (or `repports/<topic>/` for a topic that
spans packages): a `README.md` that says what was measured and what came out, a `run.sh` and what it needs, and its
runs' output in `results/`. A topic that concerns more than one package lists them in its README's frontmatter,
`packages: [<workspace>/<package>, ...]` (a bare `<package>` for one of the report's own workspace), and a report index
of each listed package's workspace links it: the workspace's `repports/README.md`, or the package's own
`repports/<package>/README.md` where it has one, never the report's own. A package of the instance need only exist: the
instance keeps no report index. `ws -C <instance> housekeeping` checks both ways (each listed package exists and one of
those indexes links the report; the index of a package, one of `.ws/manifest` or with a rule, that links such a report
is listed by it) and opens the report's folder to the other workspaces' sessions (their `additionalDirectories`). A
package's rule may link the report too, under "Where to look", when its sessions need it; the check never asks for that,
since a rule loads into every session of the package.

A report that records a state in one file, rather than running an experiment, is that file alone,
`<kind>-<YYYY-MM-DD>.md`, with `-2` on the date for a second one on a day. One about the instance and its workspaces
together goes in the instance's `reports/` (`sanity-2026-10-11.md`, written by the skill `ws:sanity`), beside the
folders of the instance's reports that run no experiment (the record of a night of sessions). One about a session's
task goes in that session's whiteboard, `~/ws/whiteboards/<workspace>-<topic>/` (`remaining-2026-10-09.md`, written
by `ws:remaining`, which also puts each piece left on the whiteboard's work list).

The instance's `experiments/` holds experiments only: a link to every workspace's report folder,
`<workspace>.<package-or-topic>`, made from the instance's `[link "experiments"]` (see
[The instance's links](../README.md#the-instances-links)), and the instance's own experiments as real folders,
`<instance>.<name>/`.

## Posting a PR ends its plan

A plan exists only while its feature is designed or built; a new feature starts a new plan. When the PR is posted:

1. Move what must outlive the PR into the package (its `docs/`, its README) or into the PR description. Work the PR
   leaves out moves into a new plan for the branch that will do it.
2. Archive the PR draft and the plan (see [Done documents are archived](#done-documents-are-archived)); their row in
   `archived/README.md` says "posted as <PR link>".
3. Follow the posted PR with `gh` (`gh pr list`, `gh pr view`); it is not tracked here.

## Done documents are archived

A document of a workspace that is done is never deleted: plans, PR drafts, issues, reports, handoffs and every other
role. It moves to the workspace's `archived/`, so the record of how something was decided stays readable and its
links can be followed:

1. **Move it under the path it had,** with `ws document mv`: `plans/<package>/<plan>/` goes to
   `archived/plans/<package>/<plan>/`. A plan or report folder moves whole, so links inside it keep working, and
   links to it from other documents are rewritten.
2. **Take it out of its indexes.**
3. **Add one row to `archived/README.md`,** a single table in date order, `Document | Kind | Retired | Why`: the
   link and title, the kind, the date, and why it was retired, with the evidence: "posted as <PR link>", "filed as
   <issue link>", "fixed in <commit>", "goal of <session> done".

Filing or fixing an issue, posting a PR and a session reaching its goal (`ws claude scope --done` archives its
handoff and adds the row itself) all archive instead of deleting. A document deleted by mistake is recovered (from
git, a backup or the session's transcript) and archived the same way.
