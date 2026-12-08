# claude-metrics: the record of the Claude Code sessions

`claude-metrics` records every Claude Code session of the workspaces, and builds tables and datasets from the record:
each message with its time and tokens, the plan's 5-hour and 7-day usage over time, the API requests no transcript
holds (compactions, titles), and the `ws claude` events. It is for the evaluations and reports that judge real
sessions. Python's standard library only; `ws bootstrap` links it as `~/.local/bin/claude-metrics`.

## Contents

- [How sessions are recorded](#how-sessions-are-recorded)
- [Where the records go](#where-the-records-go)
- [Commands](#commands)
- [The tables](#the-tables)
- [The datasets](#the-datasets)
- [The plan's usage of a session](#the-plans-usage-of-a-session)
- [Development](#development)

## How sessions are recorded

Only the sessions of a workspace record, wherever the workspace lives; a session started anywhere else runs none of
this.

| Source | Set by | What it gives |
| --- | --- | --- |
| The hook | the `ws` plugin's `hooks.json`, which every workspace enables: `claude-metrics hook` (from `PATH`) on `SessionStart`, `UserPromptSubmit`, `Stop`, `StopFailure`, `SubagentStart`, `SubagentStop`, `PreCompact`, `PostCompact`, `Notification` and `SessionEnd` | each event with its time; a copy of the transcript at `SessionEnd` and `PreCompact`; the status cache's readings |
| The status cache | a status line command that saves its input as `$XDG_RUNTIME_DIR/claude-statusline/<session>.json` (written whole, then renamed); none comes with `ws` | the plan's 5-hour and 7-day usage, the context's fill, the cost: Claude Code gives the plan's usage to no program but the status line |
| The receiver | the OpenTelemetry variables `ws bootstrap` adds to Claude Code's user settings (through `ws config --global metrics.telemetry true`), and the user service `claude-metrics-otel.service` it links and starts, once per machine | every API request's cost and tokens, including the requests no transcript holds |
| The copies | the hook at a session's end, `claude-metrics copy`, and the skill `ws:wrap-up` | the transcripts, and the files with a trailer (`*.trailer.md`) at each change |

**The status cache.** The hook reads the cache at every event and records it when the model, the plan's usage, the
context or the cost changed, dated by the file's time. Claude Code refreshes the status line just after the `Stop`
hook, so a turn's last reading is recorded at the next event: the next prompt, or the session's end. Without such a
status line, no plan usage is recorded.

**The receiver.** Claude Code turns telemetry on only from the user's settings or the environment: in a project's
`.claude/settings.json` the variables that turn it on are ignored. So the first `ws bootstrap` of a workspace on a
machine (while `metrics.telemetry` is unset in `~/.config/ws/config`) adds the variables to
`~/.claude/settings.json` (through a link, when it is one), says each one in yellow on stderr, links, enables and
restarts the receiver's user service (a receiver already running gets the installed code), then sets the key to
`true`; a settings file that is not a JSON object is left alone and said; later runs only say whether the receiver runs. By hand, the unit's path in the package:

```sh
systemctl --user link <the ws package>/lib/claude_metrics/claude-metrics-otel.service
systemctl --user enable --now claude-metrics-otel.service
```

Every session of the machine then sends its events, so the receiver keeps those of the `ws` sessions only: the
hook marks each session at its start (`$XDG_RUNTIME_DIR/claude-metrics/sessions/<id>`; without the variable,
`/run/user/<uid>` when it exists, the service's own folder, then `/tmp`), and an event of an unmarked session is
dropped unwritten. The mark comes before the hook's own record, so a record that cannot be written keeps no event
out. The hook runs at `SessionStart`, before a session's first API request, and the events
come in batches after it: checked on Claude Code 2.1.309, a first start, a resume and `claude -p`.

**A workspace that opts out.** `metrics.telemetry = false` in a workspace's `.ws/config` (or in the instance's, for
every workspace that does not set it and is not isolated) keeps its sessions' events out: the hook reads the key
at `SessionStart` and marks the session or not for as long as it runs, so the receiver drops them. A change takes
effect at the session's next start or resume, either way. It narrows the machine's setting only; the variables in `~/.claude/settings.json` and the service stay, as `~/.config/ws/config` says. The hook's
own records and the transcripts' copies are kept.

**Turning telemetry off.** Telemetry is off for the machine when either says so: `metrics.telemetry = false` in
`~/.config/ws/config` (`ws config --global metrics.telemetry false`), or `CLAUDE_CODE_ENABLE_TELEMETRY` set to `0`
in `~/.claude/settings.json`. `ws bootstrap` then sets nothing up and says why. `ws config --global
metrics.telemetry false` also takes away what an earlier setup made, at once: `ws`'s variables still holding
`ws`'s values out of `~/.claude/settings.json` (a value you changed stays; one you had set yourself to the same
value as `ws`'s goes too, since `ws` does not yet record what it added), and the service stopped and unlinked
(`systemctl --user disable --now`), keeping the recorded data; it prints each change. `true` sets it all up again
the same way; `--no-apply` writes the key alone. A workspace may also set `CLAUDE_CODE_ENABLE_TELEMETRY` to `0` in its own
`.claude/settings.json`. Otherwise every session of the machine exports to `127.0.0.1:4318`, whether the receiver
runs or not, and the receiver drops the events of sessions the `ws` plugin's hook did not mark (sessions outside
the workspaces): it writes only the `ws` sessions' events.

## Where the records go

Each workspace keeps its own sessions' records in `<ws>/metrics/raw/<source>/<UTC day>.jsonl`, the workspace being
`$WS_TARGET`, else `$WS_ACTIVE`, else `$CLAUDE_PROJECT_DIR`, the first that holds a `.ws/config`; else `$WS_HOME`.
A copied transcript goes to the workspace its session ran in. The OpenTelemetry events go to
`$WS_HOME/metrics/raw/otel/`, since one receiver serves the whole machine; the build joins them by session id. Raw
files are JSON lines, only ever appended to, and hold every prompt and reply: they stay on the machine, in no
repository.

```text
<ws>/metrics/
├── raw/
│   ├── transcripts/<project>/<session>.jsonl, <session>/subagents/
│   ├── hooks/, statusline/, ws/       <UTC day>.jsonl
│   ├── otel/                          <UTC day>.jsonl ($WS_HOME's only)
│   └── docs/<path>/<time>-<hash>.md   each change of a *.trailer.md
└── derived/                           built from raw/, safe to delete
    ├── metrics.sqlite                 the tables, joined across every workspace ($WS_HOME's only)
    ├── sessions/<name>.jsonl          each named session's timeline, without prompt, reply or tool output
    └── exports/<dataset>-<day>.csv
```

## Commands

| Command | What it does |
| --- | --- |
| `hook` | The command of every hook. Appends the event with its time to `raw/hooks/`. It keeps the ids, paths and short values Claude Code picks from a list (the trigger, the reason, the agent's type...); every other text field is replaced by its length (`<field>_chars`): the prompt, the instructions typed after `/compact`, the compaction's summary, an error's details, a notification's message, the tools' input and output, and any field a later Claude Code adds. At every event it records the status cache when it changed (once, even with two hooks at once); at `SessionEnd` and `PreCompact` it starts the copy of the session's transcript in a process of its own and returns without waiting for it. A session started on a task (`ws claude fork --task`, which sets `WS_TASK` and `WS_SUBTASK`) adds `task` and `subtask` (empty for the task's lead) to every event. It never fails the session |
| `otel [--port 4318]` | The receiver (OTLP over HTTP, JSON) on `127.0.0.1`. Keeps each `api_request` and `api_error` event with all its attributes but `user.*` and `organization.*`, the account's ids, of the sessions the hook marked (`$XDG_RUNTIME_DIR/claude-metrics/sessions/<id>`) |
| `copy [--transcripts \| --session ID] [--docs]` | Copies each transcript that grew since its last copy (and its `subagents/`), or only that session's, and each `*.trailer.md` that changed. Both by default. A transcript is copied only when it grew, so a new copy holds the old one |
| `build` | Builds `$WS_HOME/metrics/derived/metrics.sqlite` from every workspace's `raw/` in full, into a temporary file of its own renamed over the last one, so two builds at once each publish a whole database. Then it writes each named session's timeline, each `sessions/` folder written fresh and swapped in: a renamed session leaves no old file, and two names that map to one file name (`a/b:c`, `a-b-c`) each take the start of their session's id |
| `timeline <session> [--text] [--all]` | Prints a session's timeline, by name or id. `--text` joins the prompts' and replies' text from the raw transcript; `--all` shows what a fork inherited from its entrypoint too |
| `usage [<session>]` | Prints the fit of the plan's usage, or one session's share of the 5-hour and 7-day windows, by name or id ([below](#the-plans-usage-of-a-session)) |
| `export <dataset> [--out FILE]` | Writes a dataset as CSV |

## The tables

One row per thing, joined by `session_id`:

| Table | One row per |
| --- | --- |
| `sessions` | session: its `ws` name, workspace, goal, handoff, where a fork's own part starts, first and last time, model, cost Claude Code reported |
| `turns` | message that wakes the session (`trigger`: `user`, `peer`, `agent`, `notification`, `sdk`): replies, tool calls and subagents until the next, tokens by kind with the subagents', API-equivalent cost from the receiver, plan usage before and after, context at the end |
| `messages` | user message, or reply counted once per message id; `inherited` marks a fork's copy of its entrypoint |
| `tool_calls`, `subagents`, `compactions` | tool call with its target (the skill, the subagent type, the peer, the command's first word, the file), subagent with its tokens, compaction with its tokens before and after |
| `usage_samples`, `api_requests`, `hook_events`, `ws_events` | status cache reading, receiver event, hook, `ws claude` event |
| `usage_fit`, `session_usage` | window (`five_hour`, `seven_day`) with the points per USD of each kind of token fitted from its readings; session with its tokens priced by kind, its estimated points in each window, and what the readings measured while it ran |
| `eval_runs`, `eval_usage` | eval harness run (`raw/transcripts/<results>/**/stream.jsonl`, or `raw/eval/` from earlier versions) and its plan readings, kept apart from the sessions |

**A fork's own part.** A fork's transcript starts with a copy of its entrypoint's setup. The build takes its start
from the `fork` event of `ws claude` (`inherited_lines`), else from the time the registry (`.claude/sessions.json`)
says the fork was made.

## The datasets

| Dataset | Question | Columns |
| --- | --- | --- |
| `handoff_outcomes` | How good was a handoff? One row per session started from one | `handoff`, `name`, `goal`, `forked`, `first_prompt`, `last_reply`, `wall_minutes`, `active_minutes`; `turns`, `user_turns`, `peer_turns`, `background_turns`; `replies`, `tool_calls`, `subagents`; tokens by kind; `cost_usd_otel`; `compactions`, `context_first`, `context_max`; `first_turn_tool_calls`, `first_turn_lookups`, `first_turn_minutes`; `done` (the `ws claude` event); `five_hour_start` and `five_hour_end` |
| `context_curves` | Where does a session's context go? One row per main-thread reply and per compaction, own part only | `name`, `session_id`, `time`, `kind`, `turn`, `minutes` since the first prompt, `context_tokens` (input, cache read and cache write), `pre_tokens`, `post_tokens` |
| `plan_usage` | What did a session spend of the plan? One row per session with replies | `name`, `workspace`, `session_id`, `first_time`, `last_time`, `replies`, `unpriced`; `usd` and by kind (`usd_output`, `usd_cache_read`, `usd_write`); `five_hour_points`, `seven_day_points` (the estimate); `first_reading`, `last_reading`, `five_hour_rise` (all sessions together), `own_share` (the session's part of the points estimated for that span); `learning` |

## The plan's usage of a session

The status line's 5-hour and 7-day figures are the account's, in whole points, and every session counts in them at
once: no reading says what one session spent. `build` estimates it in two steps:

1. **Price** every reply of every session by kind of token, at the API's prices: output, cache reads, and
   input with cache writes (a few tokens of input per reply). A model of no known price is counted as `unpriced`.
2. **Fit** how many points a USD of each kind is worth, from the last 7 days of readings. A reading `r` says the
   window's spend since it opened (`resets_at` less the window's length) lies between `r` and `r + 1`; the weights,
   zero or more, are those that put the most spend inside its step. A reading far above what the tokens explain
   (more than 2 points of the 5-hour window, 1 of the 7-day) was spent elsewhere, on claude.ai or another machine,
   and is left out of a second fit. A figure an idle session shows again after a higher one was read is left out too.

A transcript is copied only when its session ends, compacts or wraps up, while the readings are recorded live. Until a
session's replies are copied, the readings of every window it ran in are left out of the fit (`uncopied` in
`usage_fit`): they would meet a spend that is not there yet. `ws:wrap-up` copies every transcript before it builds.

A session's share is its own tokens times the weights, whatever ran with it; next to it, the rise the readings
measured while it ran, with the session's part of that span's points. Under 7 days of readings the estimate is
marked as learning. While the kinds of token rise together, the fit cannot tell their weights apart, though its
sum stays close: the weights settle once the readings cover sessions of different mixes.

## Development

```sh
ws ci --tooling claude-metrics     # or: cd lib && python3 -m unittest discover -s claude_metrics/tests -t .
```

The tests read the fixture in `lib/claude_metrics/tests/fixture/`: a fork with an inherited setup, a reply written
as two lines, a subagent, a peer's message, a compaction, status readings, receiver events, `ws` events and one eval
run. A change of Claude Code's transcript format shows up there as a failing test. A second build from the same
`raw/` must give the same tables. `CLAUDE_METRICS_ROOT` sends every record to one folder, as the tests do.
