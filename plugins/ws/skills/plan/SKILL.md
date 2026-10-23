---
name: plan
description: Start a plan in a workspace under ~/ws, placed and shaped as the workspace's instance defines a plan (`ws document write plan`). Use whenever the user asks for a plan, a design to settle before building, a proposal with decisions to take, or "plan this first", even if they do not say "plan"; not for a work list or a PR draft.
---

# A plan

A plan says what will be built and why, and holds the decisions the user takes before the work starts. Where it
goes and what it holds are the instance's: `ws` places it, and `mdquill` writes the instance's plan kind into it.
This skill holds neither, so follow what the commands print.

## 1. Check that the role has a kind

```sh
ws document roles plan
```

It prints the role's path, its template and the index its plans are listed in. When it exits 1, stop: tell the user
its one line (no scope defines a plan kind here, or the kind is turned off) and write nothing. No plan is written in
a shape nobody chose.

## 2. Write the folder

```sh
ws document write plan <name> --package <package> [--title "<title>"]
```

`<name>` says what the plan is about, in dashes (`claude-metrics`); `--package` is the package it belongs to, the
workspace's name for a plan of the whole workspace. The command copies the role's template, writes each file of a
kind through `mdquill`, makes the trackable files (`mdtrack init`) and prints the voice. `-n` shows what it would
write.

## 3. Fill it

- Fill every part of each file it wrote, keep the headings and remove the notes, in the voice it printed.
- The decisions go where the kind puts them, each with its options and a recommendation; the user answers them, not
  the session.
- A file of no kind (the folder's `README.md` index) only gets its links checked.

## 4. What the tool adds

- **The index:** add a row for the plan to the file `roles` printed as `index`, in the form of its other rows.
- **Rounds:** a trackable file records each round with `mdtrack commit`, not git.
- **Checks:** `lint-markdown` on every file written (skill `linter:markdown`).
