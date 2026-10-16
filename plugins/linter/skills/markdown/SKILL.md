---
name: markdown
description: Check the links, anchors and structure of markdown in any workspace under ~/ws before committing or finishing. Use whenever you have written or edited any .md file (README, plan, report, issue, PR draft, rule file, docs vault, skill, CLAUDE.md), and before saying a documentation change is done, even if the user did not ask for a check.
---

# Check markdown before finishing

Run the checker on every markdown file you changed, and fix what it reports before committing or ending the task.
If a changed file holds a mermaid diagram, also follow the `linter:mermaid` skill.

## Links, anchors and structure

```sh
lint-markdown <file-or-dir>...                                     # default: current directory
lint-markdown --external <file>                                    # also checks http(s) links (network)
python3 ~/ws/scripts/linters/markdown.py <file-or-dir>...          # the same, if lint-markdown is not on PATH
```

`lint-markdown` is a link in `~/.local/bin` to `~/ws/scripts/linters/markdown.py`, made by `ws bootstrap`.
It checks that relative links and images point at existing files, `#anchors` exist (GitHub heading slugs), reference
links have definitions, headings do not skip levels, code fences are closed, and that no bare section number (`§13.2`)
is used. `--quiet` prints only problems. Exit code 1 means something is wrong. It skips `build/`, `install/`, `log/`
and `.git/`.

Files that are not documents to fix (test fixtures, copied run outputs) are exempted by a `.lint-markdown` in a folder
above them, one rule per line: `skip <glob>` leaves the file out, `no-links <glob>` checks all but its links (a text
whose examples link into an imagined document). Globs are relative to that folder; `*` crosses folders. Exempt only
what is not meant to be read as a document, never a document whose links you could fix.

Renaming a heading changes its anchor: grep the workspace (`$WS_ROOT`) and `~/ws` for links to the old slug and
update them.

## Clickable references

Section numbers are not clickable and mean nothing without the file open.

- In chat replies, cite `path/to/file.md:42` plus the heading name, never a bare `§13.2` or "section 26".
- In documents, cross-reference with relative links that name the heading:
  `[Glossary](../plans/renderer/architecture.md#glossary)`.

## Before reporting done

- Checker output is clean for every changed file (paste the summary line in the reply).
- Diagrams checked with `linter:mermaid`, if any changed.
- No proprietary project names (see the no-proprietary-references memory) and no Claude/Anthropic attribution in
  files meant for a package repository.
