# ADR-0001: A PreToolUse hook decides read-only git and gh commands, not wildcard allow rules

- **Status:** Accepted
- **Date:** 2026-10-05
- **Note:** written when the hook lived in one workspace's `.claude/hooks/`, registered in its
  `.claude/settings.json`; it now ships in the `ws` plugin (`plugins/ws/hooks/`, registered by its `hooks/hooks.json`)
  and applies to every workspace that enables the plugin.

## Context

Every Claude Code session starts in the workspace root and runs git on packages under `src/`. A Bash command either
runs at once, because an allow rule in `.claude/settings.json` matches it, or stops at a permission prompt for the
user. The user answers prompts and does not mind them for commands outside the common scope; the common scope here
is reading a package's git state (status, log, show, diff, branch, rev-parse, remote -v, fetch) and its pull requests
and issues (`gh pr list`, `gh issue view`...).

The workspace had allow rules `Bash(git -C * <subcommand>*)` and `Bash(gh -R * <command>*)`. A `*` before the
subcommand also matches options inserted there: `git -C src/x -c core.pager=cat status` ran without a prompt, and
other `-c` keys make git run any program. Claude Code warned about some of these rules at every start. Allow rules only
match text, so the alternatives each miss part of the common scope:

- Exact rules per package (`git -C src/<package> status*`) are safe but match only that spelling: an absolute path or
  a `cd` into the package prompts, and every new package needs its rules.
- `cd <package> && git ...` always prompts, whatever the rules; agents write it in most fresh sessions.
- The sandbox runs every command without a prompt, writes outside the workspace blocked, but closes the network and
  hides the credentials `gh` and `git fetch` need, and moves trust from the user's prompts to the sandbox.

These were measured with headless Claude Code sessions on 2026-10-05.

## Decision

A PreToolUse hook, [`git-gh.py`](../../plugins/ws/hooks/git-gh.py), sees every Bash command first and:

- approves `git -C <folder> <read-only subcommand> ...` when the subcommand comes right after the folder (no global
  option such as `-c` in between) and no writing option follows (`--output`, `branch -D`...); a command chained with
  `&&`, `;` or `|` only if every part is such a git command or a plain filter (`head`, `grep`, `wc`...);
- refuses a command that combines `cd` and git, asking for `git -C <folder>`, and `gh -R <repo> <command>`, asking for
  `gh <command> -R <repo>`, which the plain `gh <command>*` allow rules match; the agent retries at once;
- leaves everything else to Claude Code's allow rules and prompts.

No allow rule has a wildcard before a subcommand. The hook ignores heredoc bodies and quoted strings when it looks for
`cd` and `gh -R`. No sandbox.

## Consequences

- Reading any package's git state runs without a prompt, with a relative or an absolute path; a `cd` slip costs the
  agent one retry, not a prompt for the user. Anything else, including git with injected options, prompts.
- No per-package rules and no instruction in `CLAUDE.md`; new packages need nothing.
- The hook is code: about 100 lines of Python, with [`test-git-gh.sh`](../../plugins/ws/hooks/test-git-gh.sh)
  (run it after every change). A bug in its approval logic would approve commands without a prompt, so it approves
  only shapes the test covers and stays silent otherwise. A false positive costs a refused command; the first one (a
  heredoc mentioning `cd` and `git`) is fixed and tested.
- Revisit if Claude Code's allow rules gain a way to match a single path argument, or if the sandbox can pass
  credentials through.
