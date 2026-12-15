---
name: task
description: Start a task of a workspace under ~/ws (`ws task`, tasks/<package>/<name>/) from a one-line goal - pick its package and name, write its goal and acceptance criteria with `ws task new`, fill what it leaves out, open the G0 spec gate in its inbox, and offer the fork of its lead. Use whenever the user says `/ws:task <goal>` or `/task <goal>`, asks for a new task, or wants a piece of work that needs several forks set up as a task, even if they only say "make that a task".
argument-hint: <goal> [--package <package>] [--no-lead]
---

# Start a task

A task is one goal with acceptance criteria, split into subtasks that forks do; the user approves it at four gates
in its inbox (G0 spec, G1 decomposition, G2 contracts, G3 integration). This skill writes the spec and opens G0: the
user reviews the spec there, so do not ask about it in the chat first. Splitting and planning are the lead's (skill
`ws:lead`), never this skill's.

The argument is the goal, in the user's words. `--package <package>` picks the package; `--no-lead` skips the lead's
fork (step 5). With no goal, ask for it in one line and stop.

## 1. Pick the package and the name

```sh
ws manifest list               # the workspace's packages
ws task list                   # its tasks, to avoid a second one with the same goal
```

- **The package:** the one the goal mostly changes; the workspace's name when it changes no single package. When
  two packages fit equally, take the one whose code the criteria test.
- **The name:** two to four words in dashes, saying what the result does (`tasks-collapse-done`), unique among the
  package's tasks.
- **A task already there** with the same goal and not `done` or `closed`: stop, and name it instead.

## 2. Write the goal and the criteria

- **The goal:** one line, the result the user sees, not the work (`In the WS Tasks view, show finished tasks
  collapsed: a task with status done takes one line in the task list`). Keep the user's words where they are clear.
- **The acceptance criteria:** three to six, each one thing the reviewer can check against a diff and a run:
  what is seen, refused or printed, with the exact command or view. The last one names the checks that must pass
  (`ws ci passes, with tests for each refusal`; `npm test and npm run test:vscode pass`), read from the package's
  README.
- **Not a criterion:** how to build it (that is the lead's plan), and a wish no one can check ("fast", "clean").

```sh
ws task new <name> --package <package> --goal "<goal>" \
  --accept "<criterion>" --accept "<criterion>" ...
```

It prints the task's folder. `task.md` (or `task.trailer.md`) is the user's; you write it here as the user's hand,
before any fork works on it. Run from a session, it also adds `tasks/<package>/<name>/**` to your bounds and prints
`added ... until a lead takes the task`: the folder is yours until the lead's fork is offered (step 5), so a note the
user leaves on the task in MdNotes reaches you meanwhile.

## 3. Fill what `ws task new` leaves out

Under `## Out of scope` in the task file, replace the note with what the task does not do: the neighbouring work a
fork would be tempted to take on, one line each, and a link to the issue or plan that holds it when there is one.
Keep the headings, never touch the front matter, and in a `task.trailer.md` edit only the text above its trailer.
A task with nothing out of scope says `Nothing.`

## 4. Open the G0 gate

```sh
ws task inbox add <package>/<name> --type gate --gate G0 \
  --title "Approve the spec: <the goal in a few words>"
```

The user approves the spec in the inbox (the WS Tasks view, or `ws task inbox approve <task> i<N>`), and changes the
criteria with `ws task criterion`.

## 5. Offer the lead's fork

Unless `--no-lead`, start the lead, the session that plans and splits the task once G0 is approved:

```sh
ws claude list                 # is there an entrypoint <workspace>/<package>?
ws claude fork <entrypoint> <name>-lead --task <package>/<name> --lead \
  --goal "Lead the task <package>/<name>" --prompt "/ws:lead <package>/<name>"
```

The entrypoint is `<workspace>/<package>` when `ws claude list` shows it, else `<workspace>`. From inside a session
the fork writes a handoff that the window offers; the user starts it.

The fork also hands the task's folder to the lead, so a note on the task reaches the lead and the task's own forks,
not you:

- **At the offer:** it drops `tasks/<package>/<name>/**` from your bounds, and from every other fork that is not the
  task's own, and prints `dropped ... from the bounds of <name>: <folder> is the lead's now`. It drops it again when
  the lead starts, from a fork that took it meanwhile.
- **With `--no-lead`:** the folder stays yours until someone forks a lead for the task with `--lead`.
- **When it prints `<name> still holds <folder> (...)`:** a bound of the running session `<name>`, wider than the
  folder (`**`, `tasks/**`) or the only one it has, holds the folder, and the fork leaves it, because bounds have no
  exclusions. That session narrows its own bounds, with the `ws claude scope --set-paths` command the line gives; when
  the line names you, run it here, with the bounds you still need and without the folder.

## 6. Tell the user

At most five lines: the task (`<package>/<name>`) and its folder, the goal, the number of criteria, the G0 item to
approve, and the lead's fork (offered, or skipped). Then `lint-markdown` on the task file (skill `linter:markdown`).
