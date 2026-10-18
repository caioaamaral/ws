# linters

Checks for documentation, run before a document is done and by `ws ci`. `ws bootstrap` puts both on `PATH`.

- **`markdown.py`** (`lint-markdown`): links, images and `#anchors` resolve; headings do not skip levels; code fences
  close; no bare section numbers (they are not clickable). `--external` also checks http links. Skill
  `linter:markdown`.
- **`mermaid.sh`** (`lint-mermaid`): every mermaid diagram of `.md` and `.mmd` files parses, by rendering it with the
  Mermaid CLI (`mmdc`, installed as [the scripts README](../README.md) says). Skill `linter:mermaid`.

```sh
lint-markdown README.md docs/        # files or folders; exits 1 on a problem
lint-mermaid plans/                  # --show keeps and opens a PNG of each diagram
```
