# lib

Shell helpers sourced by other scripts; none is run on its own.

- **`mermaid.sh`:** finds the Mermaid CLI (`MMDC`) and gives a temporary folder removed on exit (`MERMAID_WORK`), for
  [linters/mermaid.sh](../linters/mermaid.sh) and [render/mermaid.sh](../render/mermaid.sh).
- **`workbench.sh`:** a throwaway copy of a workspace, outside `~/ws`, and helpers to run headless Claude Code sessions
  in it (`workbench_create`, `claude_run`, `judge`, `transcript_commands`). Older experiments
  and the `live` job of `ws ci` use it; new experiments use [the eval harness](../claude/eval/README.md), which makes
  fuller copies.
