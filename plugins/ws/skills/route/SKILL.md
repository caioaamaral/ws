---
name: route
description: Choose where a piece of work goes among the Claude Code sessions of the workspaces under ~/ws - a fork to resume, an entrypoint to fork with a topic and a goal, or one short question back - and answer it as a JSON route, writing nothing and starting nothing. Use whenever work must be sent to a session rather than done here, a chat or a window asks where a task should go, or the user says `/ws:route <task>`, "which session should take this", "route this", or "send it to the right session".
argument-hint: <task>
---

# Route work to a session

This skill picks the session that should take a piece of work. It only answers: it writes no file, starts or
resumes no session, and does not do the work. The caller (a chat turn, a window, a session or the user) resumes
or forks as the answer says.

## 1. Read the call

The arguments are either a bare task (`/ws:route soften the shadows`), read as `Task: <task>`, or these lines:

```text
Task: <what the user wants done>
Images: <n>                       the task came with n images; you never see them
Asked: <a question asked before>  repeated, in order: each question asked back about this task,
Answer: <the user's answer>       and the user's answer to it
Scope: <all | group:<name> | <workspace>>
Sessions:
[
  {"name": "...", "workspace": "...", "kind": "...", "entrypoint": null, "goal": null, "paths": [], "state": "...", "done": null}
]
```

Every line but `Task:` is optional. The line `Sessions: above` means the block was given earlier in the
conversation, in the same format, so the caller did not have to copy it into the arguments; use that block. A session has `name`, `workspace`, `kind` (`entrypoint`, `fork`, `session`,
`legacy`), `entrypoint` (a fork's entrypoint), `goal`, `paths` (the files it may touch, globs relative to its
workspace), `state` (`busy`, `idle`, `waiting`, `not-running`) and `done` (the date it was marked done, or null).

## 2. Get the sessions

With a `Sessions:` block, in the arguments or above them, route among those sessions only and run nothing.

Without one, read the list yourself, with the command that matches `Scope:`:

| Scope | Command |
| --- | --- |
| none | `ws claude list --json` (the current workspace) |
| `<workspace>` | `ws -C <workspace> claude list --json` |
| `all` | `ws claude list --json --all` |
| `group:<name>` | `ws claude list --json --all`, keeping the workspaces whose `group` is `<name>` |

The list holds `workspaces[]`, each with `entrypoints[]` (each with its own `session`, null when missing, and its
`forks[]`) and `sessions[]`; the fields are in `doc/claude-code.md`, "The JSON list". Keep only the fields above,
and only the sessions whose `done` is null. List every entrypoint, with kind `entrypoint`, even one whose
`session` is null, since a fork starts from it.

## 3. Choose

Take into account every `Asked:`/`Answer:` pair, and never ask the same question again. An answer such as
"Somewhere other than X" means X was wrong: choose anything but X.

Choose one action, in this order:

1. **resume** an existing session when its goal or paths clearly cover the task. It must be a `fork` or a `session`
   whose `done` is null, never an entrypoint. Give its exact `name`.
2. **fork** an entrypoint when no session covers the task but an entrypoint's workspace or paths clearly do. Give
   the entrypoint's exact `name` (a session of kind `entrypoint`), a `topic` of one to three words in kebab case
   (lower case letters, digits and dashes, starting with a letter or digit, e.g. `soft-shadows`), and a `goal`: one
   line saying what the new session is for. The goal describes the task only, as the session will work on it:
   never where it goes, which session it is kept apart from, or why it was routed there. Write "Soften the shadow
   edges, keeping the sonar colors", not "Soften the shadow edges, as a new fork separate from
   renderer:shadows".
3. **ask** one short question back when nothing fits, or when two choices fit equally well (two workspaces, two
   sessions). The question names the choices, e.g. "Which workspace: renderer or robots-sim?".

## 4. Answer

Write one or two lines for the person: where the work goes and why. Then end the reply with the route as one JSON
object in a block fenced as `json route`, with nothing after it:

````text
No fork covers the shadows, so a new fork of robots-sim/renderer takes them.

```json route
{"action": "fork", "entrypoint": "robots-sim/renderer", "topic": "soft-shadows", "goal": "Soften the shadow edges, keeping the sonar colors", "reason": "No fork covers the shadows; the renderer entrypoint owns them"}
```
````

The object has these fields and no others:

| `action` | Fields |
| --- | --- |
| `resume` | `session`, `reason` |
| `fork` | `entrypoint`, `topic`, `goal`, `reason` |
| `ask` | `question`, `reason` |

`reason` is one short line saying why. A caller that has a schema for the route (a chat turn's `route` field)
copies the object into it as it is.

Stop there. Do not resume, fork or start the work yourself, even when the answer makes the next step obvious; a
caller that is a session runs it after the answer: `ws claude fork <entrypoint> <topic> --goal "<goal>"`, or
`ws claude resume <session>`.
