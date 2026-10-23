---
name: bench
description: Measure or compare something in a workspace under ~/ws the way the user wants it done, as a report folder (`repports/<package>/<name>/`) with a sandbox, a run script and recorded results, leaving the user's desktop and system untouched. Use whenever a plan needs numbers to choose (a stack, a display server, a library, a runtime), or the user asks to benchmark, measure, profile, compare or try out options, even if they do not say "benchmark".
---

# A benchmark in a workspace

A plan choice rests on numbers someone can rerun: a folder with the question, the scripts, the raw results and what
they mean. The tools come from a sandbox, and the run never reaches the user's display or system. A report that
compares tools it must unpack has a sandbox; one that measures what is already installed has none.

## 1. The report folder

`repports/<package>/<name>/` in the workspace (`<name>` says what is compared: `display-benchmark`):

| File | Holds |
| --- | --- |
| `README.md` | the question, what is measured, results, findings, limits, reproduce (see step 5) |
| `setup.sh` | builds the sandbox, when the run needs tools the machine lacks |
| `run.sh` | runs the cases in phases, a smoke phase first, printing capsule's progress lines; `run.sh --smoke` runs the smoke phase alone, `run.sh <case>...` runs only those, no argument runs all; always started under `capsule` (step 2) |
| `results/<stamp>/` | `results.jsonl` (one line per case) and a folder per case with its raw files (logs, captures, CSVs) |
| `sandbox/` | made by `setup.sh`; not committed, `rm -rf` removes it |

Add a row to the workspace's `repports/README.md` (package, link, the question). The plan links the report and holds
the conclusion; the report holds the numbers.

## 2. Tools: the sandbox

Follow the skill `caioaamaral:sandbox` for unpacking tools (`setup.sh`, `sandbox/env.sh`) and isolating the run
(the layers the run needs). Never `apt install`, `pip install` into the system or `npm -g`; language packages go in
the report folder (a `node_modules/`, a venv). Docker or a VM only when the user asks. A tool that would need root or
a system change: stop and ask.

Every run starts under [capsule](https://github.com/caioaamaral/capsule), in the background, and is watched with
`Monitor`: `capsule [--mem <size>] [--fence <layers>] [--display none] --log results/<stamp>.capsule.log ./run.sh`.
capsule caps the run's memory, puts it in `bwrap` with the layers asked, keeps the full log (with `--log`, next to
the results instead of the report folder's top; `mkdir -p results` first, capsule does not make the folder) and lets only its progress lines reach the agent. So `run.sh` runs in
phases and prints those lines, with the `phase` snippet of `caioaamaral:sandbox` ("Phases and progress lines"):

- **Smoke first:** `run.sh --smoke` runs phase 1 alone, one case of one variant, and stops; read its
  `PHASE 1 smoke DONE` line and its record, then start the full run. To stop a run that went wrong, `touch` the stop
  file the `START` line names (`run.sh` checks it between cases as `$CAPSULE_STOP`, set only inside the run).
- **One `CASE <name> <key>=<value>...` line per case:** the same pairs as its line in `results.jsonl` (step 3).
- **An `ALERT <what>` line** for a failed case or a broken check of step 4, so the watcher hears it at once.

`--display none` takes `DISPLAY`, `WAYLAND_DISPLAY` and `XAUTHORITY` out of the run, and `--fence tmp` hides
`/tmp/.X11-unix`, so the window check of step 4 gets the user's display from variables set before capsule:
`BENCH_USER_DISPLAY="$DISPLAY" BENCH_USER_XAUTHORITY="$XAUTHORITY" capsule ...`; it reaches the X server through its
abstract socket. With `--fence net=none` that socket is out of reach too: check the windows before and after the run,
outside it.

A hook from the user's dotfiles refuses a `run.sh`, or a build under `repports/` or `scratchpads/`, started without
capsule or in the foreground.

## 3. Cases

- **Each case its own process**, so its numbers belong to it alone (and a crash takes only it down).
- **One record per case**: the case prints `key=value` pairs, the script appends them as one JSON line to
  `results.jsonl`. Values are numbers or single words (`failed`, `none`, `yes`), so the line stays greppable.
- **Failures are results**: a case that fails is recorded with `failed` in the field it could not fill, and its log
  stays in its folder; never dropped, never retried silently. A setup failure (a server that does not start) gets
  its own record (`starts=no`).
- **Name the source of each number** (a tool, a log, a timer), and the workload size (resolution, duration,
  repetitions, warm-up), in the README's table of what is measured.

## 4. The user's machine, recorded per case

Nothing appears on the user's display, no key or click reaches it, nothing on the system changes without asking.
Each case records that it held, with the checks of `caioaamaral:sandbox` ("Checks to record"):

- `user_new_windows`: windows that appeared on the user's display during the case (`none`, or their class).
- `crash_reports`: new files in `/var/crash` since the run started.

A case that broke either is a finding: say what happened and which layer fixes it, then fix it before the run for
the record.

## 5. One clean run for the record

Scripts change while cases fail. Once `run.sh` is final, run every case again with it, in one run: that stamp is the
one the README reports. A case rerun alone afterwards (a flaky start) is said so in the README, with both stamps,
and the folder of the failed attempt kept under a telling name (`<case>-failed-start`). Earlier stamps from
development go away before the report is done.

## 6. The README

| Section | Says |
| --- | --- |
| Title, first paragraph | the question, and the plan section that needs the answer (linked) |
| Sandbox | what `setup.sh` unpacks, how the run is isolated, and why each layer (or "none needed") |
| What is measured | the cases (how each is set up) and the metrics (meaning, source) as tables |
| Results | the stamp, the machine (OS, CPU, GPU, driver), one table, one row per case; a chart only when the table hides the shape (`dataviz`), drawn by a script in the folder from `results.jsonl` |
| Findings | what the numbers mean for the question, each in bold first, then the evidence |
| Limits | what is not measured, proxies, one machine, one run, cases rerun alone |
| Reproduce | `./setup.sh` once (its size), the exact `capsule` command the run used (its `--mem`, `--fence` and `--display`), then `./run.sh [<case>...]`, where results land |

Lint it (`linter:markdown`).

## 7. Carry the results

- The plan: the conclusion and a summary, one number per quantity, linking the report for the rest.
- The package's rule, if the run found a lasting pitfall (`ws:wrap-up`).
- The vault, when the knowledge outlives the project (how a kind of tool behaves, not which one this project
  picked): skill `caioaamaral:vault`. The vault keeps its own copy of the experiment
  (`~/obsidian/<topic>/experiments/<name>/`) with project names removed, never a link back.
