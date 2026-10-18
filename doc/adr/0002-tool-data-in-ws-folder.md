# Inside a workspace, a tool keeps its data in `.ws/<tool>/`

This record covers where another tool keeps its files inside a workspace: a document tool's kinds, a linter's
settings, anything a tool would otherwise put in a `.<tool>/` folder at the workspace root. It needed deciding
because `ws` now places documents with the help of other tools (`mdquill` writes a document's content from its
kind), and each of them looks for its own folder.

## Decisions

### D1: Inside a workspace, a tool's data MUST live in `.ws/<tool>/`

A workspace (a folder holding `.ws/config`) keeps every tool's data under `.ws/`, one folder per tool, named after
the tool: `mdquill`'s kinds of a workspace `robots-sim` live in `robots-sim/.ws/mdquill/`. The instance (`~/ws`)
follows the same rule in its own `.ws/`. Outside the workspaces a tool keeps its usual `.<tool>/` folder (a notes
vault's `.mdquill/`).

**Rationale:** `.ws/` already holds what makes a folder a workspace (`config`, `manifest`); one hidden folder for
the setup keeps the workspace root to its documents and packages, and a reader finds every tool's data in one
place.

### D2: `ws bootstrap` MUST tell each tool the folder name; the tool MUST NOT read `ws`'s files

A tool finds its folder alone, by walking up from the document's folder as it already does. `ws bootstrap` adds the name
`.ws/<tool>` to the list of folder names the tool's own config searches. For `mdquill`, its config gets:

```ini
[lookup]
    dirs = .mdquill .ws/mdquill   ; its own name first, then the one inside a workspace
```

The tool never reads `.ws/config` and never calls `ws` to find its folder.

**Rationale:** the tool stays usable without `ws` (outside the workspaces, or on a machine without it), and `ws`
stays the only one that knows what a workspace is. The coupling is one line in the tool's own config, written by
the side that knows both.

## Considered options

- **`.<tool>/` at the workspace root, as outside:** set aside because every tool would add a hidden folder beside
  `src/` and `plans/`, and nothing would say which belong to the workspace setup.
- **The tool asks `ws` where its folder is:** set aside because the tool would then depend on `ws` and fail
  without it.
- **`ws` passes the folder on every call** (a `--scopes` list): kept for what only `ws` can decide, the order of the
  scopes under its lookup policy, but not needed for a tool to find its own folder.

## Consequences

- **`ws bootstrap` writes into other tools' configs:** one line per tool, idempotent; a tool that is not installed is
  skipped with a note.
- **A new tool that keeps data in workspaces** needs its line in `ws bootstrap` and nothing else in `ws`.
- **An isolated workspace** (one that ignores the instance) still has its tools' folders in its own `.ws/`, so it
  works as before.
