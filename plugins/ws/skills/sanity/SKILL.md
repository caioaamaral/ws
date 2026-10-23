---
name: sanity
description: Sanity check of everything the ~/ws tooling depends on, across every workspace, ending in a report with an action plan. Covers what `ws ci` does not (the user-level Claude Code setup the dotfiles own, plugin records and caches, running-session files, handoff start commands, .code-workspace folders, paths and facts in agent-facing text). Use when the user asks for a sanity check, a health check or an audit of ~/ws, after a change that moves things across workspaces (a CLI rework, renamed sessions or commands, rules or skills moved to the dotfiles, a new workspace), or when something "looks inconsistent" (sessions shown wrongly, a skill or hook not loading, a doc naming a command that fails).
---

# Sanity check of ~/ws

`ws ci` checks one workspace at a time and the tooling's files. This check also covers what sits between them, and
the text agents read. It has two halves:

- [check.sh](check.sh) does the mechanical part;
- reading the text against the code is your part, since a script cannot judge it.

It only reads; fixes come after the user picks them.

## 1. Run the mechanical checks

```sh
check=${WS_HOME:-$HOME/ws}/.claude/plugins/ws/skills/sanity/check.sh
"$check"            # ws ci + housekeeping in every workspace, then the probes
"$check" --probes   # the probes only, under a second
```

The full run takes a few minutes, so start it in the background. Each problem prints as `PROBLEM <area>: ...`, and
the logs go to `~/.local/state/ws/sanity/`. A failed `ws ci` or housekeeping line points to its log there.

The `ci/run` guard fails when a job changes the real `sessions.json`. A session forked during the run changes it too: compare
the `created` time of the new fork in `sessions.json` with the run's before you call it a leak.

## 2. Read the text against the code

What the probes cannot see: claims in prose. Split it into parallel read-only agents, one per area. Tell each agent
not to edit anything, and to report each finding with:

- a severity: broken, stale or cosmetic;
- `path:line`;
- the offending text;
- the fix.

Areas:

- **The user-level Claude Code setup.** Compare the links in `~/.claude/rules` and `~/.claude/skills` with their
  dotfiles targets. Check that the dotfiles' `modules/claude/settings.json` keys and `skills.conf` were applied, and
  that `installed_plugins.json` and `known_marketplaces.json` match the plugins really used. Check that the
  `MEMORY.md` indexes and their files agree, and look for memories that repeat a global rule or name paths that are
  gone.
- **The commands.** Take the real list from `ws help` and each `ws <command> --help`. Grep every `CLAUDE.md`,
  `README.md`, `.claude/README.md`, rule, handoff, skill (`~/ws/.claude/plugins/*/skills`, the dotfiles' bundles),
  plan, `templates/workspace/` file and hook message for commands, flags, variables or files that do not exist, or
  that do something other than the text says.
- **The facts.** Find each claim of a `CLAUDE.md`, rule or README that the filesystem or another document
  contradicts. Examples: a folder said to exist; where presentations, preferences or the autoproj skills live; which
  plugins a workspace enables; session names from before a renaming.
- **The workspaces.** Look at what housekeeping only lists: handoffs whose task is done, entrypoints that are
  missing or stale, a workspace that cannot be activated, and `.code-workspace` files older than the template.

Leave out `archived/`, `scratchpads/`, package sources under `src/`, and historic text inside reports.

## 3. Write the report

Verify every broken finding yourself before you write it down. Then write the report to
`$WS_HOME/reports/sanity-<YYYY-MM-DD>.md` (`-2` on the date for a second one on a day), in this layout, which the
last one there also shows:

- the date, the Claude Code version (`claude --version`) and the workspaces covered;
- the finding in a few lines;
- a table of the existing checks per workspace;
- the action plan, in steps:
  - broken first, then stale text grouped by cause, plugin records and caches, workspace layout, the smaller tooling
    items;
  - each item says what is wrong, where (relative links), the fix, and its owner: **user** (with Claude Code
    closed, or a setup to run), **tooling** (a session in `~/ws`), **dotfiles**, or the workspace's name;
  - each item the probes catch is marked *probe*.

Check it with `lint-markdown` (skill `linter:markdown`).

Then present the plan in chat, broken items first, with the owners. Ask the user which ones to fix.

- **A workspace's fix:** before you edit a file of another workspace, or a file inside the bounds of a running
  session (`ws claude peers`), send that session the item instead (SendMessage).
- **A user item:** give the exact commands.
- **A recurring problem:** suggest a new probe for `check.sh`. When it catches a class of problem a probe can see,
  add the probe in the same change.
