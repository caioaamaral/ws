# render

- **`mermaid.sh`** (`render-mermaid` on `PATH`): renders mermaid diagrams to PNG so their layout can be looked at:
  every diagram of a markdown file, the one whose fence starts at a given line, or a whole `.mmd` file. The linter
  only says whether a diagram parses; this shows what it looks like. Skill `linter:mermaid`.

```sh
render-mermaid --out /tmp/d plans/x.md:42    # the diagram whose fence is at line 42; --open shows it
```
