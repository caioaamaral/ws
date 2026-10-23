---
name: handoff
description: Hand a task to a new session in a workspace under ~/ws: write the handoff the workspace's instance defines (`ws document write handoff`), then ask for the fork that takes it (`ws claude fork --handoff`). Use whenever the user asks to hand off, delegate, fork or start a session for a piece of work, or a task should go to another session, even if they only say "give that to a new session".
---

# A handoff

A handoff is the brief a new session starts from: what to do, what exists, how to check it and when it is done.
What it holds is the instance's: `ws` places it, and `mdquill` writes the instance's handoff kind into it. This
skill holds neither, so follow what the commands print.

## 1. Check that the role has a kind

```sh
ws document roles handoff
```

When it exits 1, stop: tell the user its one line and write nothing; a fork can still be asked with
`ws claude fork <entrypoint> <topic> --prompt -`, its brief on stdin.

## 2. Write it whole

```sh
ws document write handoff <name> [--title "<title>"]
```

`<name>` is the topic of the fork, in dashes (`role-skills`). Fill every part, keep the headings and remove the
notes, in the voice it printed; the frontmatter's `entrypoint`, `topic`, `goal` and `paths` are the fork's: the
entrypoint it forks (`ws claude list`), its topic, its goal in one line and its bounds. The handoff must be whole
before the next step: a ws window offers it as soon as the fork is asked, and it is never filled in afterwards.

## 3. Ask for the fork

```sh
ws claude fork <entrypoint> <topic> --handoff <the file written>
```

Inside a session, fork starts nothing: it adds the fork's fields to the handoff and prints the command that starts
it, which a ws window offers. Give the user that command. Its goal and paths default to the frontmatter's.

## 4. Checks

`lint-markdown` on the handoff (skill `linter:markdown`).
