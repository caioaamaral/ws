# Architecture decision records

Decisions about the tool: its commands, its checks, its Claude Code setup (plugins, hooks) and the conventions it
asks of the workspaces.

Each record is one file, `NNNN-short-title.md`, numbered in order, and copied from
[`template.md`](template.md). The title states the decision. Each record groups
related decisions as `D1`, `D2`, ... and uses
[RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) keywords (MUST, SHOULD, MAY).
Never delete a record: a later record supersedes it and links back to it.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-git-permissions-hook.md) | A PreToolUse hook decides read-only git and gh commands, not wildcard allow rules | Accepted |
| [0002](0002-tool-data-in-ws-folder.md) | Inside a workspace, a tool keeps its data in `.ws/<tool>/`, and `ws bootstrap` tells the tool the folder name | Accepted |
| [0003](0003-task-layer.md) | Work is organized in tasks above forks (`tasks/<package>/<name>/`), approved only at four gates through one inbox | Proposed |
