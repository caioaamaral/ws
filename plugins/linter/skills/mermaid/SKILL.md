---
name: mermaid
description: Check and render mermaid diagrams in any workspace under ~/ws before committing or finishing. Use whenever you have written or edited a mermaid diagram (a ```mermaid block in a .md file, or a .mmd file), and before saying a documentation change that touches one is done, even if the user did not ask for a check.
---

# Check and look at mermaid diagrams

A diagram must parse, and a diagram that parses can still be useless: check it, then render it and look at it.
The markdown around it is checked by the `linter:markdown` skill.

## Needs the Mermaid CLI

Both commands need `mmdc`. If they exit 2 saying it is missing, tell the user to install it (needs `nodejs` and
`npm`; see `~/ws/scripts/README.md`); do not install it yourself:

```sh
npm install -g --prefix ~/.local @mermaid-js/mermaid-cli@11
```

## Check

```sh
lint-mermaid <file-or-dir>...                                      # every diagram parses
~/ws/scripts/linters/mermaid.sh <file-or-dir>...                   # the same, if lint-mermaid is not on PATH
```

It prints `FAIL <file>:<line>` and the parser error for each broken diagram; exit code 1 means one failed.

## Render and look

```sh
render-mermaid --out <scratchpad> <file>:<line>                    # PNG named <file>_L<line>.png
~/ws/scripts/render/mermaid.sh --out <scratchpad> <file>:<line>    # the same, if render-mermaid is not on PATH
```

`<line>` is the line of the mermaid fence; without it every diagram of the file is rendered. Open the PNG with the
Read tool and look at it: crossing edges, unreadable labels, a diagram much wider than tall. Put renders in
`$WS_ROOT/scratchpads/<package-with-dashes>/` or the session scratchpad, never next to the document.

## Before reporting done

- Every changed diagram checked (paste the summary line in the reply).
- Rendered and looked at if its layout changed.
