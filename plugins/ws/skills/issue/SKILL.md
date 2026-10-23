---
name: issue
description: Record an issue of a package in a workspace under ~/ws as the workspace's instance defines one (`ws document write issue`), numbered and listed in its index. Use whenever a bug, a missing feature or a problem found along the way should be kept for later instead of fixed now, or the user asks to file, note or open an issue, even if they only say "write that down".
---

# An issue

An issue keeps a problem found, or a feature missing, until it is fixed or filed. Where it goes and what it holds
are the instance's: `ws` places and numbers it, and `mdquill` writes the issue kind the workspace uses (the
instance's, or the user's own). This skill holds neither, so follow what the commands print.

## 1. Check that the role has a kind

```sh
ws document roles issue
```

When it exits 1, stop: tell the user its one line and write nothing.

## 2. Write it

```sh
ws document write issue <name> --package <package> [--kind <variant>] [--title "<title>"]
```

`<name>` says what is wrong, in dashes (`ci-changed-files-too-long`); the command takes the next free number. Fill
every part, keep the headings and remove the notes, in the voice it printed: what was seen, how to reproduce it, the
exact error.

## 3. What the tool adds

- **The indexes:** add a row for the issue to the file `roles` printed as `index`, and to the package's own
  `README.md` in the same folder as the issue when there is one, in the form of their other rows.
- **Filing or fixing it** moves it under `archived/` at the path it had (`ws document mv`), out of its indexes.
- **Checks:** `lint-markdown` on every file written (skill `linter:markdown`).
