# Scripts

Plain executables shared by every workspace, grouped by purpose. Each one runs on its own (`--help` prints its
usage); `ws` does not wrap them. `ws bootstrap` links the three linters and renderers into `~/.local/bin` (on `PATH` on
Ubuntu) under short names:

| Name on `PATH` | Script |
| --- | --- |
| `lint-markdown` | `linters/markdown.py` |
| `lint-mermaid` | `linters/mermaid.sh` |
| `render-mermaid` | `render/mermaid.sh` |

Each folder has its own README: [claude](claude/README.md) (its [eval](claude/eval/README.md) harness), [git](git/README.md),
[linters](linters/README.md), [network](network/README.md), [render](render/README.md), [lib](lib/README.md).

| Script | Purpose | Run by |
| --- | --- | --- |
| `linters/markdown.py` | Links, images, anchors and structure of markdown files (`--external` also checks http links; a folder's `.lint-markdown` exempts fixtures and run outputs; a `.trailer.md` is read through `mdtrailer cat`) | `lint-markdown [<path>...]`, the `linter:markdown` skill, `ws ci` |
| `linters/doc-links.py` | The links of every document of a workspace: every `.md` below its root and every row of mdquill's tables (from `mdquill ls --json`; read directly without it, and for a scope it does not read), nested workspaces and an ignore list left out (`[lint "links"]` in `.ws/config`); a document that is a link to nothing, a missing file or anchor; in `whiteboards/`, only the links that lead nowhere | `ws ci` (job `doc-links`) |
| `linters/mermaid.sh` | Every mermaid diagram of `.md` and `.mmd` files parses (renders it with the Mermaid CLI) | `lint-mermaid [<path>...]`, the `linter:mermaid` skill, `ws ci` |
| `render/mermaid.sh` | Renders diagrams to PNG to look at their layout: `<file>[:<fence line>]` | `render-mermaid --out <dir> <file>:<line>` |
| `git/amend-commit.sh` | Folds a change into an older commit and rebuilds the commits after it; never pushes | the `ws:amend` skill |
| `network/claude-probe.sh` | Whether the current network lets Claude Code through, without calling Claude: interface, DNS, proxies, public IP, then per endpoint DNS, TCP time, TLS issuer (an unknown one means a proxy inspecting TLS) and the HTTP answer; exit 0 when the API is reachable (it answers 401 without a key) | by hand |
| `claude/eval/session-eval.py` | Runs fresh headless Claude Code sessions under several setups (workspace, extra rules, skills, output style, settings, memory) on cases with checks, in the live state of `~/ws` and `~/.claude` or one saved in `~/snapshot/ws/` (`--reference`), and reports score, tokens and plan usage per setup and case; saves the state of each run there. A suite (setups and cases) lives with what it evaluates, named by its path | the `run.sh` of an experiment about the sessions' context |
| `claude/eval/test-guards.py` | Tests the cost guards of `session-eval.py` (the session guard, the run guard, the estimate) on a fake session and a small ledger of its own; no real session | the `scripts` job of `ws ci` |
| `claude/eval/test-results.py` | Tests what `session-eval.py` does with a run's files: the transcript moved into the workspace's metrics store with a link left in the results, and that link still read once its report moved; no real session | the `scripts` job of `ws ci` |
| `lib/mermaid.sh` | Helpers sourced by the two mermaid scripts; not run directly | |
| `lib/workbench.sh` | Throwaway copies of a workspace and headless sessions in them; sourced, not run directly | older experiments about the sessions, the `live` job of `ws ci` |

The mermaid scripts need the Mermaid CLI (`mmdc`), installed once per user (needs `sudo apt install nodejs npm`):

```sh
npm install -g --prefix ~/.local @mermaid-js/mermaid-cli@11
```
