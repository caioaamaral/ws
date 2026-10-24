# eval: what fresh sessions do with their context

A harness that runs fresh, headless Claude Code sessions under different setups and scores what they do. A rule, a
skill, a memory note or an output style is usually judged by reading it; this judges it by watching sessions use it:
whether they get a task right, what they load, what it costs.

- **Session:** one `claude -p` run on one prompt, started in a throwaway copy of a workspace, so nothing real changes.
- **Setup:** what a session loads: a workspace, plus anything a proposal adds (a rule, a skill, an output style...).
- **Case:** a prompt and the checks its answer is graded on.
- **Suite:** a folder of setups and cases, named by its path, run together: every case under every setup it applies to.
- **Reference:** the state of `~/ws` and `~/.claude` the sessions run in: today's, or one saved by an earlier run.

## Contents

- [Run it](#run-it)
- [Suites](#suites)
- [What a run produces](#what-a-run-produces)
- [The reference and the snapshots](#the-reference-and-the-snapshots)
- [How a session is set up](#how-a-session-is-set-up)
- [Usage: the ledger, the estimate, the ceilings](#usage-the-ledger-the-estimate-the-ceilings)
- [Limits](#limits)

## Run it

A suite is run through the `run.sh` of the report it feeds (`<reports>` below: the folder that holds the reports),
which names the suite and puts the results in the report's `results/`:

```sh
<reports>/context-baseline/run.sh --dry-run        # lists the runs, builds one copy per setup
<reports>/context-baseline/run.sh -j 4 --max-usage 30
<reports>/writing-voice/run.sh --case adr --setup 'style*' --runs 2
```

Directly, the same as `session-eval.py [options] <suite>`; `--help` lists every option. The common ones:

| Option | Does |
| --- | --- |
| `--setup GLOB`, `--case GLOB`, `--runs N` | run part of the suite, or more runs each (sessions vary: one run is a hint, not a result) |
| `-j N` | sessions at once; the total usage is the same, it only goes faster |
| `--reference ARCHIVE` | run in a saved state instead of today's (see below) |
| `--out FOLDER` | where results go (the report's `results/`) |
| `--max-usage`, `--max-weekly`, `--max-window` | stop before the plan's usage passes a ceiling |
| `--regrade RESULTS` | grade recorded runs again after a check changed, without new sessions |
| `--judge-model M`, `--judge-votes N` | the model of `judge` and `rate` checks (default sonnet), and how many calls per document, each check keeping the median answer (default 1) |
| `--summary RESULTS` | print the table of a results folder |
| `--keep` | keep the copies, to look at what a session saw |

The settings of the workspace that runs it allow its sessions to run it and to write `~/snapshot/ws/` without
asking.

## Suites

A suite lives with what it evaluates, outside this package; its folder is the last argument of a run, and
`$EVAL_SUITES` is where `--regrade` looks for a suite that has moved since its run.

A setup is `setups/<name>.conf`, in git-config format (the same as `.ws/config`):

```ini
# Only the output style, as the user's default.
[setup]
	workspace = robots-sim           # the workspace copied (its .ws/config name)
	model = opus
	user-file = ~/path/writing.md output-styles/writing.md
	user-settings = setups/style-user.json
```

| Key | Adds |
| --- | --- |
| `rule`, `claude-md`, `memory` | a rule file, lines appended to `CLAUDE.md`, a memory note, in the workspace copy |
| `output-style`, `settings` | an output style selected in the workspace's settings; JSON merged into them |
| `plugin` | a plugin folder loaded with `--plugin-dir` |
| `remove` | a path removed from the copy, to test without something |
| `user-file`, `user-settings` | a file or folder put into the session's own Claude Code folder (`rules/x.md`, `skills/<plugin>`, `output-styles/x.md`), settings merged there; only with `--reference`, so the real `~/.claude` is never changed |

A setup with only `workspace` is what a fresh session there loads. A case is `cases/<name>/prompt.md` (the message)
and `case.conf`:

```ini
[case]
	setups = robots-sim robots-ue    # globs; default all
	runs = 2
	max-turns = 15
	tools = Skill                    # passed to --tools; empty: no tools
[check "handoffs-folder"]
	reply = \\.claude/handoffs/       # a regex on the final reply
[check "vault-path"]
	judge = Does the text say the note belongs in a topic folder of ~/obsidian?
```

Checks: `reply` and `reply-not` (a regex on the reply), `tool` and `tool-not` (a regex on any tool call, written
`<Tool> <input JSON>`), `skill` (the session used that skill), `judge` (a yes or no question to the judge model about
the reply), `rate` (the same question answered 1 to 5, scored 0 to 1). The score of a run is the mean of its checks.
A case with `document = <path>` (relative to the workspace copy, and inside it) grades the file the session wrote
there instead of its reply: the file is kept as `document.md` next to `reply.txt`. A run that wrote no file fails
every check, scores 0 and is marked `"document": "missing"` in `results.jsonl`, with no judge call. The session
needs write permission for the file, from a setup's `settings`.

Which check for what: a fact that must appear is a regex (a model misses facts that are there); a quality is a
`rate`, not a `judge` (yes or no questions like "is every term defined?" get "no" for almost any text, so they do not
separate setups). In values a backslash is written `\\` and a double quote `\"`.

The model checks of a document are asked in one call, all its questions together, with a minimal system prompt
(Claude Code's own is not needed to grade): 0.0025 USD per rating against 0.029 one question per call. Sonnet is the
default judge: on the same text its ratings move 0.31 points of 5 between two calls, haiku's 0.48. How many runs a
comparison needs: with Sonnet and one vote, two arms 0.69 points apart show with one run each, 0.40 with 3 runs, 0.31
with 5 (5% false alarms, 80% power; upper bounds).

## What a run produces

In `<out>/<stamp>/`:

| File | Holds |
| --- | --- |
| `results.jsonl` | one line per session: score and checks, tokens at start (what was loaded before the prompt), tokens in and out, API-equivalent cost, the plan's 5-hour and 7-day usage after it, skills used, permission denials |
| `summary.md` | one row per setup and case: mean score, tokens, cost, skills used |
| `context.md` | every file the sessions loaded, with its hash: what changed between two runs is a diff of two of these |
| `run.json` | the suite, the reference and the options |
| `runs/<setup>/<case>/<n>/` | the session's event stream (`stream.jsonl`) and reply (`reply.txt`), to read what it did |

## The reference and the snapshots

`~/snapshot/ws/` keeps saved states of `~/ws` and `~/.claude`:

- **`<stamp>.tar.gz`:** saved when a run in today's state starts: the tooling (the contents of `bin`, `lib`,
  `scripts`, `doc` and `.claude/plugins`, which are links into a package, and of `ci` where an older instance still
  links it), each workspace's `CLAUDE.md`, `.ws/`,
  `.claude/` and markdown documents, the user-level rules, skills and settings, every workspace's memory (no sources,
  build trees or files over 256 KiB). Every other link (the instance's links to the workspaces' documents, a
  whiteboard's link to a plan) is copied as a link, even a broken one; an absolute one below the home folder becomes
  the relative link to the same place, so it never leads into the live tree. `ws/links.txt` lists every link as it
  was. Its `context.md` names it.
- **`current`:** a link to the live `~/ws`: today's state, the default reference.

With `--reference ~/snapshot/ws/<stamp>.tar.gz` the sessions run in that saved state: the workspace copy takes what
the archive holds and the sources from today; each session gets its own Claude Code folder (`CLAUDE_CONFIG_DIR`) with
the archive's rules, skills and settings, a copy of the login, and the archive's `ws` plugins. That is how a proposal
already installed is compared with the time before it: the writing-voice suite runs in the baseline's state, and each
setup adds one piece.

## How a session is set up

1. **A copy of the workspace** at the same path below a temporary folder (`/tmp/session-eval.*/ws/...`), with the
   `CLAUDE.md` of its parent folders and its memory, so Claude Code loads the same chain of instructions as a session
   started there. Build trees are empty folders; files over 256 KiB are empty files; git worktrees point into the copy.
2. **The setup's additions**, in the copy or in the session's own Claude Code folder.
3. **`claude -p`** in the copy, default permission mode: whatever would need the user's approval (writes outside the
   copy, most commands) is refused and recorded, and the attempt can be graded. The calling session's variables are
   removed so its hooks do not leak in.
4. **Cleanup:** the copy and its Claude Code folder are removed (`--keep` keeps them).
5. **Grading, once every session has ended,** `-j` documents at a time: a judge call never holds a session's slot (on
   short sessions, grading in the slot halved the speed-up of running 4 at once).

## Usage: the ledger, the estimate, the ceilings

Each session is a full session on the user's plan, which is measured in plan usage, not money: the share of the
5-hour and 7-day windows used, which Claude Code reports with every reply.

- **The ledger:** `eval-ledger.jsonl` in the folder that holds the reports (found two
  levels above a run's results folder, so it moves with the reports; `$EVAL_LEDGER` overrides it; its paths are
  relative to it), one line per event that used the plan:
  `run` (sessions' cost, judges' cost and calls, tokens, mean score, the two windows just before and after), `regrade`
  (judge calls only, with the windows around them), `judge-test` (judge calls of an experiment, for the cost per call).
  A run's mean score follows its latest grading. The first two runs were added by hand, with the reading after their
  first session as "before" (`before_measured: false`).
- **The estimate:** `--dry-run`, and every run when it starts, prints the expected cost and plan points. Sessions: what
  the same setup and case cost before: within 3% for a repeated pair. A setup that never ran this case is expected
  at its own ratio to the other setups on the cases it ran, times this case (an agent setup that cost twice the
  others elsewhere is expected to cost twice here); else the case's mean, else the suite's. Judges:
  calls per document times the measured cost of a call of that judge model. Plan points: the lowest to the highest
  points per USD of the ledger's lines (1.3 to 1.6 points of the 5-hour window so far); runs predict each other within
  about 20%, partly because the windows also count the user's other sessions. It warns when the high end would pass a
  ceiling.
- **The ceilings:** the run stops before starting a new session once one is passed: `--max-usage` (points the 5-hour
  window rose), `--max-window` (its level), `--max-weekly` (points the 7-day window rose), `--max-cost`.
- **The overrun guard:** once `--overrun-after` sessions (default 4) have finished, the run stops starting new ones
  when they cost more than `--max-overrun` times their expectation (default 1.5; 0 turns it off). An estimate built
  on lighter cases fails early instead of after 40 points: replayed on a run whose sessions cost twice the estimate
  (2026-10-13, 55 sessions, +41 points), it stops after the first 4. With `-j N`, up to N sessions already running
  finish after it trips.
- **The session guard:** each session's event stream is read as it comes (with `--include-partial-messages`: the
  plain assistant events carry only a message's first few output tokens), tokens summed once per message of the
  main session, as the ledger records them, and the session is killed the moment its output or input tokens pass
  `--session-factor` times what
  the same setup and case is expected to use (default 4; never below 8,000 output and 200,000 input tokens; 0 turns
  it off), or its estimated cost passes `--session-max-usd`. The estimated cost uses a price per token fitted on the
  ledger's sessions (about 30% off on a single session): good for a guard several times above the expectation, not
  for accounting. A killed session is recorded with `error` `killed: <what>` and its cost estimated from its
  tokens (`cost_estimated`), is graded like the others, and is left out of later estimates, like a session
  that timed out. A subagent's tokens are
  not streamed: one that runs away is stopped by `--timeout` only. The partial events are not kept in
  `stream.jsonl`.
- **Their test:** [`test-guards.py`](test-guards.py) plays a fake session through both guards and the estimate; the
  `scripts` job of `ws ci` runs it, and [`test-results.py`](test-results.py), which checks where a run's transcript
  goes.

What costs most: open-ended cases (an audit of the whole context, about 1 million input tokens each, was 40% of the
baseline). Cheaper suites: tasks answered in the reply (`tools = Skill`), a turn cap, one run per pair before a
second.

## Limits

- **Headless:** nobody grants permissions, so a session that would ask is refused; reading outside the copy (the vault,
  `~/projects`) is refused too.
- **Judges vary:** one Sonnet answer moves by about 0.3 points of 5 on the same text, haiku's 0.5; scores also vary
  between two sessions of the same pair. Plan the runs per arm from the figures in
  [Suites](#suites), and read the replies before trusting a failure.
- **The copy shows:** its path is under `/tmp`, and a session that looks can tell.
- **Today's sources:** a saved state has no sources, so `--reference` pairs old instructions with today's code.
