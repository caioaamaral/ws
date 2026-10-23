---
name: pr
description: Draft the pull request of a package's branch in a workspace under ~/ws as the workspace's instance defines a PR draft (`ws document write pr`), listed in its index, before it is posted. Use whenever a branch is ready for review and needs its description, or the user asks for a PR, a PR draft or a pull request description, even if they only say "write the PR".
---

# A PR draft

A PR draft is the description of a branch, written in the workspace before it is posted, so it can be read and
corrected first. Where it goes and what it holds are the instance's: `ws` places it, and `mdquill` writes the PR kind
the workspace uses. This skill holds neither, so follow what the commands print.

## 1. Check that the role has a kind

```sh
ws document roles pr
```

When it exits 1, stop: tell the user its one line and write nothing.

## 2. Write it

```sh
ws document write pr <topic> --package <package> --branch <branch> [--title "<title>"]
```

`--branch` is the branch's name, as the draft's file is named. Fill every part from the branch's commits and their
checks, keep the headings and remove the notes, in the voice it printed. Commits and their messages follow the skill
`caioaamaral:commit`; the draft names no session and no assistant.

## 3. What the tool adds

- **The index:** add a row for the draft to the file `roles` printed as `index`, in the form of its other rows.
- **Posting it:** only when the user asks, with the draft's body; the draft then moves under `archived/` at the path
  it had (`ws document mv`), out of its index.
- **Checks:** `lint-markdown` on the draft (skill `linter:markdown`).
