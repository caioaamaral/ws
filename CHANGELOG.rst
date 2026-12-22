=========
Changelog
=========

All notable changes to this project are documented here.

The format follows `Keep a Changelog <https://keepachangelog.com/en/1.1.0/>`_
and the project adheres to `Semantic Versioning <https://semver.org/spec/v2.0.0.html>`_.

Unreleased
==========

Added
-----

- The plugin ``ws-inbox@ws``, the ws inbox as a channel plugin: once it is installed and allowed in Claude Code's
  managed settings, ``ws claude fork`` and ``resume`` start a session with its inbox and no "Loading development
  channels" question. Opt-in: ``ws bootstrap`` prints the steps, which need ``sudo``, and never takes them; without
  them, sessions start as before.
- ``ws task subtask pr`` records the pull requests a subtask waits for, and ``ws task prs`` reads them with ``gh``. A
  subtask is done only once its PRs are merged (``subtask done`` refuses before), and the approval of G3 makes a task
  ``merging``, a new status, until none is open, then ``done``. ``ws task show`` lists the PRs still open; its JSON
  gains ``prs`` (a subtask's), ``prs_open`` and ``done`` (the task's).
- ``ws task inbox add --type approval --for s<N>|lead --command '<line>'``: an inbox item for the risky commands of a
  fork, such as a force-push, which must name the commit it replaces and the commit it pushes. No Claude Code session
  can approve one. The answer is sent to the fork, which still meets the usual permission prompt. Items have ``fork``
  and ``commands`` in their JSON.
- The stop hook of a task fork asks once for the skill ``ws:wrap-up`` when the fork's subtask is done, or for the
  lead when the task is, then lets the session wait for the user to close it. While the task is ``merging``, the
  lead's and the active forks' stops first run ``ws task prs``.
- ``ws:route``, a skill of the ``ws`` plugin: it chooses where a piece of work goes, a fork to resume, an
  entrypoint to fork with a topic and a goal, or one short question back, and ends its reply with that route as a
  JSON object (``action`` with ``session``, ``entrypoint``, ``topic``, ``goal`` or ``question``, and ``reason``) in
  a block fenced as ``json route``. It routes among the sessions its caller passes, or reads
  ``ws claude list --json`` itself, and writes and starts nothing: the caller resumes or forks.
- A role key ``made-by``: the command that makes the role's documents (``made-by = ws task new`` for the role
  ``task``). Such a role needs no template, ``ws document write`` refuses it and names the command,
  ``ws document roles`` shows it as ``made-by``, ``ws bootstrap`` writes the command as its kind's mdquill ``via``,
  and the job ``templates`` checks it.
- ``ws task``: tasks above forks (ADR 0003). A task is a folder of the new role ``task``
  (``tasks/<package>/<name>/``, linked by the instance's new ``[link "tasks"]``) with ``task.md`` (goal, acceptance
  criteria, lead, status, the gates G0 to G3) and one file per subtask, decision, inbox item and review, written only
  by ``ws task`` under the task folder's lock, numbers taken with ``O_EXCL``. Commands: ``new``, ``list``, ``show``,
  ``close``, ``subtask propose|approve|park|done``, ``decision add``, ``inbox add|list|approve|changes|park``, each
  with ``--json``; the shapes are in ``doc/claude-code.md``, "Tasks as JSON". Each answer to an inbox item is sent to
  the task's lead as a request.
- ``ws claude fork --task <task> --subtask s<N>|--lead``: a fork on a task, bounded by its subtask's paths, with
  ``task`` and ``subtask`` in its ``sessions.json`` entry and ``list --json``, and ``WS_TASK``/``WS_SUBTASK`` in its
  environment. Its start hook adds its task, subtask and open inbox items, and lists the task's running forks first
  among its peers; ``ws claude brief ask`` without ``--side`` sends its blocking questions to the inbox instead;
  ``claude-metrics`` records ``task`` and ``subtask`` in every event.
- ``ws claude request --queue`` leaves a request for a session running without the ws inbox, for its next start.
- ``ws config`` applies a key that changes something outside its file when it sets or unsets it, and prints what
  changed (``--no-apply`` writes the file alone): ``ws config --global metrics.telemetry false`` takes ``ws``'s
  OpenTelemetry variables out of ``~/.claude/settings.json`` and stops the receiver's user service, its data kept;
  ``true`` sets both up at once. A step that cannot run (a settings file that is not a JSON object, or
  Claude Code's own settings turning telemetry off for ``true``) puts the key back as it was. ``ws bootstrap`` sets telemetry up through the same step, so its warning now reads ``ws config:``.
- A skill per document role in the ``ws`` plugin, ``ws:plan``, ``ws:report``, ``ws:handoff``, ``ws:issue`` and
  ``ws:pr``: each checks its role with ``ws document roles``, stops on its reason, writes with ``ws document write``
  and adds what the tool knows (the index row, the run script, the fork that takes a handoff); none holds a
  template or a voice.
- ``ws document roles [<role>]``: the roles of the active workspace, each with its kind and whether a document can
  be written from it (on, off, missing), checking the role's kind and every kind its template's files name in the
  scopes ``ws document write`` uses; with a role, its fields, its template and the index its documents are listed
  in, and exit 1 with the one line saying why when the role has no kind to write from.
- A ``SessionStart`` hook of the ``ws`` plugin (``ws document --session-hook``) tells the session and the user when no
  ``.ws/mdquill/kinds/`` is where ``ws document write`` looks (a workspace cloned alone, or isolated without kinds of
  its own), so the role skills whose kind the instance defines are off, or when mdquill does not look for
  ``.ws/mdquill`` folders and has to.
- ``ws ci`` runs its jobs in three layers: this package's, then the instance's (``<instance>/ci/``, for a workspace
  the instance lists and that is not isolated), then the workspace's own, a later layer's job replacing one of the
  same name; the tool's trigger lines, and the instance's for another workspace, never match a file under ``src/``.
  ``ws ci --list`` prints the layers. A ``ci/`` reached through a link is never a layer; the runner's old test, a
  ``ci/`` holding ``run`` is the tool's, is gone.
- The instance template's ``[link "ci"]`` section: the instance's ``ci/`` links to each workspace's ``ci/``, beside
  its own ``jobs/`` and ``triggers``, which its ``.gitignore`` tracks. The template declares seven sections. A
  ``[link]`` section's optional ``keep`` names the instance's own entries beside its links (``keep = jobs triggers``):
  a workspace whose link would take one, or go below one, is reported and gets none.
- ``lint-markdown`` reports an empty file and one holding only frontmatter.
- ``session-eval.py``: a case with ``document = <path>`` grades the file the session wrote there, relative to the
  workspace copy, instead of its final reply; the file is kept as ``document.md`` next to ``reply.txt``. A run that
  wrote no file fails every check and is marked ``"document": "missing"``.
- The instance's links: ``ws housekeeping`` on an instance (and ``ws bootstrap`` there) makes the links its
  ``[link "<name>"]`` sections of ``.ws/config`` declare, relative, where their target exists: ``plans/<ws path>``,
  ``issues/``, ``prs/``, ``scratchpads/`` and ``metrics/`` per workspace, ``experiments/<ws>.<report>`` per report
  folder. It never replaces what is in the way, never removes a link (a stale one is reported), and skips a section
  that would leave the instance; ``--check`` changes nothing. In a workspace it only says when the instance's links
  to it are behind. The instance template declares six sections.
- ``ws housekeeping`` checks a report's ``packages:`` list both ways (each listed package exists and a report index
  of its workspace links the report, ``repports/README.md`` or the package's own ``repports/<package>/README.md``; a
  package's index that links such a report is listed by it; a package of the instance need only exist) and
  opens the report's folder to the other workspaces' sessions (their ``additionalDirectories``, the user's own entries
  kept, never removed).
- ``ws housekeeping`` deletes the closed requests past the kept days (``ws claude request --prune [--check]``).
- The ``ws ci`` job ``doc-links`` (``scripts/linters/doc-links.py``): the links of every document of the workspace
  under test, every ``.md`` below it and every row of mdquill's document tables (from ``mdquill ls --json``; read
  directly without it, and for a scope it does not read), nested workspaces and an ignore list left out (``src/``, ``scratchpads/``, ``archived/``,
  ``templates/``, ``metrics/raw/``, run output, the ``[source]`` clone, and ``[lint "links"] ignore`` of the
  workspace's and the instance's ``.ws/config``). A document that is a link to nothing is a problem, and so is a link
  to a missing file or anchor; in ``whiteboards/`` (``[lint "links"] symlinks-only``) only the links that lead nowhere
  are.
- ``ws task review prepare <task> s<N> --range <repo>@<base>..<head>``: the reviewer's worktree, a detached git
  worktree at the head in ``scratchpads/<package>/wt-review-<name>-s<N>-<short head>``, and the subtask's ``test``
  pointed at it, if any (else the stop hook's ``ws ci`` jobs), chosen again each time the worktree is reused.
  ``ws task review add`` removes it; ``--clean`` removes a task's. The reviewer tests there instead of the package's
  checkout.
- ``ws task review run [--worktree <path>] '<command>'``: runs a command in a review worktree's ``bwrap`` sandbox, the
  machine read-only but the worktree, a scratch HOME and ``/tmp``, no display. The reviewer works out a package's build
  and tests from the package itself (its CI workflow, README, scripts) and runs them so; its hook allows that and no
  list of package kinds, and refuses a substitution that is not single-quoted, which would run before the sandbox.
- ``ws task subtask test <task> s<N> "<command>"``: the lead or the user sets a subtask's test command whatever its
  status (``""`` removes it).
- ``ws task criterion add|set|drop``: the user changes a task's acceptance criteria (a dropped one is kept in
  ``task.md``, so an id is never given twice); refused to a fork on the task, which proposes a change with an inbox
  item of the new type ``criterion``, approved by ``--item`` as the change is applied. The lead is told.
- ``ws task subtask assign <task> s<N> --fork <session>``: the lead or the user gives a subtask to a fork, which may
  own several; the guard lets it write the handoff notes of each.
- ``ws task inbox add --supersedes`` marks the old item ``superseded_by`` and, for a gate, points the gate at the new
  item; a gate answered ``changes`` takes its next item only so. ``ws task inbox list`` lists the items answered
  ``changes`` that nothing supersedes yet after the open ones, "(with the lead)", with ``with_lead`` in their JSON
  and ``inbox_with_lead`` in a task's.
- ``ws task`` writes ``task.md``, the subtasks and the inbox items as trackable files, ``<name>.trailer.md``, made by
  ``mdtrack init`` when ``mdtrack`` is on ``PATH``, so MdNotes can take notes on them. Every ``ws task`` write keeps
  the file's trailer byte for byte, and its reads leave the trailer out. Older tasks with plain ``.md`` files are read
  and written as they are, and numbering counts both names. ``show --json`` gives the task's own file as
  ``task.file``; ``path`` is unchanged. The task guard and the Stop hook take ``<name>.trailer.md`` as
  ``<name>.md``, and the skill ``ws:lead`` answers a note with ``mdnotes reply``, never resolving it.
- Waits: a task fork waiting on the user in its own session shows in ``ws task inbox list`` (``waiting in their
  session:``, and ``waits`` in its JSON), ``ws task show`` (``waits``) and ``ws task list --json`` (``waiting``). The
  new hook ``task-wait.py`` records three kinds, one per session in ``$XDG_STATE_HOME/ws/waits/``: a permission dialog
  left open, a call auto mode refused (``PermissionDenied``), and a turn that ended on a question. Each ends when the
  fork gets past it; a session that ended or is not running keeps a refusal or a question as ``ended``, to answer by
  resuming it. ``ws task wait clear <task> <session>`` lets one go. The stop hook's question rule moves into
  ``hooks/shared/reply.py``, which both hooks read.

Changed
-------

- ``ws claude fork --task <task> --subtask s<N>`` without a topic names the fork ``<task-name>-s<N>-<title>``
  (``bridge-s1-adapter``: the subtask's title in lower case, cut at a word to 30 characters), and ``--lead``
  ``<task-name>-lead``, so a fork's name says which task it works on. While done forks hold that name, the next
  one is numbered (``bridge-s1-adapter-2``). A topic given by hand still wins; a fork without ``--task`` still needs
  one.

- In a fork on a task, the notice that comes with requests (the start hook's and the ws inbox's) no longer says to
  propose the work in the chat and wait for the user: the lead is sent to the task's inbox (``ws task inbox add``), a
  worker to its lead. A session outside a task gets the same notice as before.
- ``ws claude list`` and the other commands that read the transcripts' headers (name, first message, start
  folder) keep them in ``$XDG_CACHE_HOME/ws/headers.json`` (``~/.cache/ws``), keyed by the transcript's path, mtime
  and size: only a transcript that changed is read again, and one that only grew is read from where its entry
  stopped, so a rename shows in the next list. The file is written once per run, atomically; a broken one is a miss.
- ``ws manifest``, ``ws package``, ``ws workspace``, ``ws status``, ``ws activate``, ``ws deactivate``,
  ``ws housekeeping`` and ``ws bootstrap`` are written in Python (``ws.commands``), with the same options, output and
  exit codes; no command is a bash script any more. What stays bash is the activated shell's start file and ``wcd``
  (``lib/ws/shell/``), the completion and ``ci/run``. ``lib/ws/links.py`` is the module ``ws.lib.links``, and the
  allow rules every workspace's settings hold, with the checks of the job ``settings``, are ``ws.claude.settings``.
  An option given no value (``ws package new --kind``) is refused as the other wrong options are, exit 2.

- The skills' reports: ``ws:sanity`` writes ``~/ws/reports/sanity-<date>.md``; ``ws:remaining`` writes into the
  session's whiteboard and puts each piece left on its work list; ``ws:overview`` reads them there.

- ``doc/workspace-content.md`` describes the roles, how an instance defines their kinds and what each role's skill
  adds, instead of the formats of issues, plans, ADRs and PR drafts, which are now the kinds of each instance.
- The skill ``ws:bench``: every report's ``run.sh`` starts under ``capsule``, in the background and watched, and runs
  in phases, a smoke phase first, printing capsule's progress lines.
- ``ws document write`` and ``mv`` follow mdquill's ``--config-dir`` (it replaced ``--scope``) and no longer pass
  ``--scopes``, which mdquill dropped: mdquill's walk finds the scopes. ``ws housekeeping`` writes the lookup policy
  into the scopes' configs instead (``[lookup] root = true`` in the instance's and in an isolated workspace's,
  ``order = outer-first`` in the instance's for ``lookup.order = instance-first``), ``--check`` reports a line
  missing or left over, and a root written in an isolated workspace is followed by the rows it hides. A workspace
  outside its instance no longer sees the instance's kinds. Needs an mdquill with ``--config-dir``.
- ``ws claude list --json`` reads the running sessions, the workspaces, their registries and each peer's bounds
  once per run (``peers.Shared``) instead of once per running session: the peers of 50 running sessions took 3.5 s
  of the list, now 0.4 s. The output is the same; ``peers.of`` and ``peers.describe`` take the shared reads as an
  optional argument.
- A task's folder moves from the session that wrote the task to its lead, so a note on a task's files reaches the
  lead, not the writer. ``ws task new``, run from a session, adds ``tasks/<package>/<name>/**`` to that session's
  bounds. ``ws claude fork --lead`` drops each bound inside the task's folder from every fork that is not the task's
  own, when the lead is offered and again when it starts. For a wider bound (``**``, ``tasks/**``) it prints a
  "still holds" line with the ``ws claude scope --set-paths`` command that narrows it.

Fixed
-----

- A fork whose subtask is done is no longer held by that subtask's test, which nobody may change any more and which
  cannot pass once the fork's worktree is removed after the merge: the stop hook checks neither the tests nor the
  handoff notes of a done subtask, its own or one assigned to it, and asks for the wrap-up instead.
- A fork quit before its first message (a ``sessions.json`` entry with no transcript and no running process) kept
  its subtask, or its task's lead, for good: ``ws claude fork --task`` and ``ws task subtask assign`` refused every
  other fork, and a new fork under the same name, with "end it first", which no session could do. Such a fork now
  holds nothing, and ``ws claude list`` shows it as ``never started`` instead of hiding it. A fork started but not
  yet running (between ``ws claude fork`` and Claude Code's first file) can lose its subtask the same way; a handoff
  not started holds nothing, as before, and starting it once another fork has the subtask is refused, naming that
  fork.
- ``ws task``: a write of a trackable task file recorded no mdtrack round, so ``mdtrack check`` listed it as changed
  by hand; each command now records one round per file it changed, ``ws task <command>``. A note mdnotes wrote while
  a command rewrote the file was lost; the write now starts again when the file changed meanwhile. A failed
  ``mdtrack init`` left the files the command had made (a plain subtask, an empty item); they are now removed.
- ``ws task``: a note mdnotes wrote in the instant between a command's last check and its rename was still lost.
  ``store.write`` now holds the trailer lock, the ``flock`` on the file's folder that mdtrailer, mdnotes and mdtrack
  take from mdtrailer 0.3.0 on, from its read to its rename. A note written meanwhile waits and is kept. The lock is
  taken without mdtrailer, so it holds whatever version is installed; with older tools, the retry above stays. It
  waits up to ``MDTRAILER_LOCK_WAIT`` seconds (10), then fails with nothing written.
- ``ws bootstrap <url>`` left its staging folder ``~/ws/.bootstrap.XXXXXX`` behind when the clone failed or the
  clone could not be placed; it is now removed whatever happened. Those an earlier run left stay: remove them by
  hand.
- ``ws bootstrap <url>`` of an instance into a ``~/ws`` that already holds one of its files moved the instance's
  other files (its ``.git`` too) beside it, then failed: it now refuses before moving anything, and names the
  files to move away (exit 2).
- ``ws bootstrap <url>`` into an empty folder already at the workspace's place moved the clone inside it, as
  ``<folder>/clone``, then refused it as holding no workspace: the clone now takes the folder's place. A workspace
  whose ``.ws/config`` gives no ``workspace.name``, or a name or group that leads out of ``~/ws/<group>/<name>``
  (``..``), is refused with a ``<path>`` asked for, and so is a link at the workspace's place.
- ``ci/run`` counted the files under a workspace's ``metrics/raw/`` as changes, so the markdown job linted the copies
  ``claude-metrics`` keeps in ``metrics/raw/docs/`` and failed on their relative links, which point nowhere from
  there. ``metrics/raw/`` and ``metrics/derived/`` are now left out of the change list, like ``scratchpads/`` and
  ``archived/``; ``metrics/README.md`` still counts.
- ``ws claude scope --done`` archived a fork's handoff without its row in mdquill's table of documents, so
  ``mdquill check`` reported the row as lost; the row now follows the file to ``archived/``, as with ``ws document mv``.
- ``ws document write`` gave a ``<number>`` already taken by a document archived from the same folder (an issue
  ``0011`` while ``archived/issues/<package>/0011-...`` existed); it now counts that folder under ``archived/`` too.
- ``lint-markdown`` dropped ``<...>`` inside inline code from a heading's anchor, as if it were an HTML tag:
  ``## Reports: `repports/<package>/` `` gave ``#reports-repports``, where GitHub gives
  ``#reports-repportspackage``. Tags and link targets are now stripped outside inline code only.
- ``session-eval.py`` saved every workspace's scratchpads and reports into a snapshot of ``~/ws``, following the
  instance's links to them, and failed under capsule's fence, and on a broken link (rsync exit 23). It now follows
  only the tooling's links (``bin``, ``lib``, ``scripts``, ``doc``, ``.claude/plugins``, and ``ci`` where an
  instance still links it) and copies every other link as a link, a broken one too (an absolute one below the home folder made relative), all listed in
  ``ws/links.txt``.
- ``ws document write`` wrote from a kind a scope had turned off (``mdquill kinds <kind> off``); it now refuses
  before making anything, as for a kind no scope defines.
- ``ws document mv`` of a tracked document (a file or a folder) to a place its repository ignores (the instance's
  whiteboards) staged it there through ``git mv``; each moved file ignored where it lands now leaves the index
  (``git rm --cached``), its deletion staged. A path is read as itself, never as a pattern (``n[1].md``), and
  ``mdtrack init`` runs with the command's own ``PATH``.
- ``ws claude fork --handoff <file>`` without ``--goal`` or ``--paths`` wrote an empty goal and no paths over the
  ones the handoff's frontmatter holds, so the fork started without them. The handoff's ``goal`` and ``paths`` are
  now the defaults of the missing arguments, inside a session and out; an argument given still wins. ``paths`` is
  read as a JSON list, a YAML flow list of plain globs (``[src/a/**, docs/**]``) or a block list; a value of another
  shape is left out with a warning. A handoff reused after a decline carries the goal and paths its last fork was
  given.
- ``ws document`` keeps mdquill's table of documents: ``write`` gives each document its row in the workspace's own
  table (``<workspace>/.ws/mdquill/documents.tsv``, the folder made when missing) instead of the user's, and keeps a
  trackable file's row through ``mdtrack init``; ``mv`` takes a document's row along in the table that holds it
  (``mdquill retrack``), or into the new workspace's table, with a new id, when that table does not cover the new
  place, and exits 1 when a row could not follow. ``write`` refuses before making anything when mdquill does not
  look for ``.ws/mdquill`` folders (``ws bootstrap`` sets that), and both say when mdquill is too old for the table.
- ``session-eval.py`` moves each run's transcript (``stream.jsonl``) into the workspace's metrics store and leaves a
  link in ``results/``, as the README and the workspace's ``.gitignore`` already said: the transcripts, which hold
  whole prompts, stay out of the reports' repositories. They go next to the sessions' transcripts, in
  ``metrics/raw/transcripts/<results>/`` (the results folder's path in the workspace, its slashes as dashes) under
  their path in ``results/``, instead of ``metrics/raw/eval/``; ``claude-metrics build`` reads both. A link broken
  by a move of its report (into ``archived/``) is still followed, and a move that fails keeps the transcript in
  ``results/`` with a warning.
- ``ws ide`` opened the workspace's root folder when its ``<name>.code-workspace`` was missing, which left out the
  file's settings (VS Code then watched every folder, ``files.watcherExclude`` not applied). It now opens nothing,
  exits 2, and names the file and a ``.code-workspace`` its root has under another name, or else the template
  ``ws workspace new`` copies it from.
- ``ws`` takes its files from its own checkout again, whatever ``WS_TOOL`` the environment holds, as the bash
  ``bin/ws`` did: a session started through another checkout's ``ws`` (a sandbox the VS Code extension's checks use)
  inherited that ``WS_TOOL``, and once the sandbox was gone, ``ws claude`` was "no command" and ``ws ci`` failed.
  ``common.sh``, ``ws-workspace`` and ``scripts/lib/workbench.sh`` take it from their own place too, and ``ws ci``
  run without the clone (``ws`` installed as a wheel) says so instead of a traceback.
- ``claude-metrics`` received no OpenTelemetry event: Claude Code ignores the variables that turn telemetry on in a
  project's ``.claude/settings.json``, where ``ws bootstrap`` wrote them. ``ws bootstrap`` now adds them to the
  user's Claude Code settings, once per machine (``metrics.telemetry`` in the global config), says each one in yellow,
  links and starts the receiver's user service, and takes them out of the workspaces' settings. The receiver keeps
  only the events of the sessions the ``ws`` plugin's hook ran in, and none of a workspace whose ``.ws/config`` sets
  ``metrics.telemetry`` to false.
- ``ws claude`` events: ``prune`` and a fork that replaces one never started write their ``rm`` events;
  ``relocate --rename-sessions`` writes its ``rename`` events in the workspace relocated to; a rename is an event
  once it is saved, and only once across sessions (every change to the registry is made under a lock on
  ``sessions.json``); ``handoff_version`` is the handoff as written.
- ``relocate --rename-sessions`` moves the briefs and requests in the workspace relocated to.
- The session name's export: on a line of its own when another hook's last line has no newline, and none for a
  fork without a name.

Changed
-------

- ``ws`` is a Python package (``pyproject.toml``, ``lib/ws/``), installed by ``ws bootstrap`` with
  ``uv tool install --editable`` so that ``ws`` and ``claude-metrics`` on ``PATH`` run the clone itself (links to
  ``bin/`` without uv). The entry point, ``ls``, ``config``, ``ide``, ``exec`` and ``ci`` are Python; the other
  commands still run as ``lib/ws/ws-<command>``, unchanged.
- ``ws document`` is part of the package (``ws.documents``): the same commands, output and exit statuses, the roles
  read through ``ws.roles`` instead of ``common.sh`` and mdquill's config written without git. Its search is every
  other command's: ``~/ws`` itself is a workspace there, so ``~/ws/src/`` is left out like any workspace's
  packages. A trackable file role's ``write`` prints the path the file ends at (it showed ``<name>.md/.trailer.md``).
- ``ws claude`` is part of the package (``ws.claude``), and the script ``lib/ws/ws-claude`` is gone: the same
  commands, help, output, hook texts, files and exit statuses, held to what the script printed by recorded cases.
  It reads ``.ws/config`` itself instead of running ``git config`` for each workspace, so ``peers --hook``, run on
  every prompt, takes about a third less time. ``python -m ws.claude`` runs it without the dispatcher.
- ``ws config`` reads and writes ``.ws/config`` and the global config itself, without git. The options it keeps
  (``--get``, ``--get-all`` and ``--get-regexp`` with a value pattern, ``--list`` with ``--name-only``, ``-z``,
  ``--show-origin``, ``--add``, ``--unset``, ``--unset-all``, ``--edit``) print what ``git config`` printed and
  exit with its status; the others (``--type``, ``--bool``, ``--default``, ``--replace-all``, ``--get-urlmatch``...)
  are refused. An ``[include]`` is read as a section and never followed, as ``git config -f`` read it. A write
  through a link changes the file it points at.
- A workspace whose ``.ws/config`` cannot be read is still listed by ``ws ls`` with empty fields, now with a
  warning that says why; ``ws config`` on it fails with the reason.
- The ``ws`` plugin's hooks run ``ws`` and ``claude-metrics`` from ``PATH``, else from ``$XDG_BIN_HOME`` or
  ``~/.local/bin``, instead of ``~/ws/bin``, through the plugin's ``hooks/run.sh``. When neither program is found, the
  session starts with a message saying the hooks are off, instead of failing silently.

Added
-----

- The skill ``ws:overview``: one page, ``~/ws/whiteboards/README.md``, on what is going on across every workspace:
  the running sessions and where each stopped (asked to each session), the decisions waiting for the user, the work
  not started and what changed lately.
- ``-q`` and ``-v`` before the command: errors only, or debug lines too.
- Specifications of the package (pytest with pytest-describe, the ``test`` extra): the jobs ``unit`` and
  ``integration``, which ``ws ci`` runs first, and ``smoke``, read-only on the machine's own ``~/ws``.
- ``claude-metrics usage`` and the dataset ``plan_usage``: each session's share of the plan's 5-hour and 7-day
  windows, estimated from its tokens priced by kind and points per USD fitted from the account's readings; the skill
  ``ws:wrap-up`` prints it.
- The ``ws`` command and its commands (``lib/ws/``), with the bash completion; the tool's files (``WS_TOOL``) are
  found apart from the workspaces (``WS_HOME``, default ``~/ws``), so ``~/ws`` can link to the package.
- Scripts: markdown and mermaid linters, mermaid renderer, amend helper, network probe, session evaluation harness.
- ``ws ci``: the checks of a workspace and of this package.
- ``ws ci`` reads a workspace's own ``ci/triggers``, and a ``src/<package>/...`` line fires on a change inside that
  package.
- The templates ``workspace/``, ``instance/`` and ``package/``, used by ``ws workspace new`` and ``ws package new``.
- Each workspace a git repository: ``ws workspace new`` makes it one and lists it in the instance; ``ws bootstrap``
  prepares the machine and a workspace (cloned first from a URL, its upstream from ``[source]``, every workspace of an
  instance); ``ws status`` shows what is not committed or not pushed. ``ws bootstrap`` replaces ``ws setup``.
- The Claude Code marketplace ``ws``: plugins ``ws`` (skills and hooks) and ``linter``.
- ``claude-metrics``: the record of every Claude Code session of the workspaces (the ``ws`` plugin's hook, a status
  line's cache, an OpenTelemetry receiver, the copies of transcripts and trailer files), the tables built from it,
  each session's timeline and the datasets ``handoff_outcomes`` and ``context_curves``; ``ws bootstrap`` links it
  and writes the OpenTelemetry variables into each workspace's settings.
- Documentation: architecture, Claude Code setup, workspace content formats, ADR-0001.
- Roles and templates: ``ws setup`` installs the built-in templates into ``~/.local/share/ws/templates/``, and the
  roles and their lookup come from the instance's ``.ws/config``; ADR-0002, a tool's data in ``.ws/<tool>/``.
- ``ws document mv``: moves a document with every link to it rewritten; ``ws setup`` sets git's diff and merge
  drivers for trackable files (``*.trailer.md``), and ``lint-markdown`` reads them through ``mdtrailer cat``.
- ``ws document write``: starts a document where its role puts it, its content from ``mdquill write``.
- ``ws setup`` guards the ``plan`` and ``report`` kinds in mdquill, so those documents start with
  ``ws document write``.
- ``ws claude brief``: a session keeps the brief of its goal (done, next, the questions it leaves open) in
  ``.ws/agents/briefs/``, told how at every start; ``ws setup`` and ``ws new`` give every workspace the allow rule
  ``Bash(ws claude:*)``.
- ``ws claude request``: a session asks another one, the request kept in ``.ws/agents/requests/`` and shown to it by
  a hook at its next start or prompt; inside a session, ``ws claude fork`` writes a handoff in
  ``.ws/agents/handoffs/`` for a ws window to offer; ``ws claude list --json`` for tools.
- ``~/ws`` is a workspace of kind ``instance``: ``ws`` finds it by name, its sessions, checks and housekeeping
  leave the workspaces nested in it out, and ``workspace.isolated`` keeps its ``CLAUDE.md`` and rules out of a
  workspace's sessions.
- ``ws claude`` events: each fork, resume, scope, done, refresh, rename and rm is a JSON line in
  ``<workspace>/metrics/raw/ws/<day>.jsonl``, for a metrics pipeline; the ``SessionStart`` hook gives a session's shell
  commands its name, ``WS_SESSION_NAME``, which mdtrack and mdnotes (0.2.0 on) sign with.
- The ws inbox: ``ws claude fork`` and ``resume`` start each session with a Claude Code channel, ``ws claude inbox``,
  which pushes the requests left for it into the running session; ``ws claude request`` accepts a running session
  whose inbox is alive. ``claude.channel = false`` turns it off for a workspace.
- ``ws claude peers`` compares the sessions of every workspace ``ws ls`` finds, not only those of the group, and
  resolves a bound's fixed prefix through links before comparing, so a bound through a link meets one on the real
  path.
