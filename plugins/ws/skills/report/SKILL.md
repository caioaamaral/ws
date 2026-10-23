---
name: report
description: Start a report in a workspace under ~/ws (an investigation, a benchmark, a check, a trial...), placed and shaped as the workspace's instance defines a report (`ws document write report`), with its folder and run script. Use whenever the user asks to investigate, measure, check, try out or survey something and keep what was found, or asks for a report, even if they do not say "report".
---

# A report

A report answers one question with runs someone can repeat: the report itself, a run script and the results of
each run, in one folder. Where the folder goes and what the report holds are the instance's: `ws` places it, and
`mdquill` writes the instance's report kind into it. This skill holds neither, so follow what the commands print.

## 1. Check that the role has a kind

```sh
ws document roles report
```

It prints the role's path, its template and the index its reports are listed in. When it exits 1, stop: tell the
user its one line and write nothing.

## 2. Choose the variant, then write the folder

`mdquill kinds` lists the kinds of the workspace; those that extend `report` are its variants (a benchmark, an
investigation...). Pick the one that fits the question, or `report` itself.

```sh
ws document write report <name> --package <package> [--kind <variant>] [--title "<title>"]
```

`<name>` says what is asked, in dashes (`display-benchmark`). The command copies the role's template (the report,
its index, the run script and the folders beside it), writes each file of a kind through `mdquill`, makes the
trackable files and prints the voice. `-n` shows what it would write.

## 3. The run script and its runs

The folder's files and what each holds are the template's, and the report's kind says what the report records of
them. Whatever the template's run script is, make it run the cases in phases, a smoke phase first, with the
progress lines and the sandbox of the skill `caioaamaral:sandbox`; tools it needs are unpacked into the folder,
never installed on the system. Start every run under `capsule`, in the background, and watch its progress lines; a
measurement that compares options follows the skill `ws:bench` as well.

## 4. Fill it, and what the tool adds

- Fill every part of the report from the results, keep the headings and remove the notes, in the voice it printed.
- **The index:** when `roles` printed an `index`, add a row for the report in the form of its other rows.
- **Rounds:** the report records each round with `mdtrack commit`, not git.
- **Checks:** `lint-markdown` on every file written (skill `linter:markdown`).
