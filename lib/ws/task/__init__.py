"""`ws task`: tasks above forks (the package's ADR 0003). A task is one goal with acceptance criteria, split into
subtasks that forks do, with an inbox where the user approves the work at four gates.

A task is a folder of the role `task` (`tasks/<package>/<name>/` by default) holding one file per item: `task.md`,
`subtasks/s<N>.md`, `decisions/d<N>.md`, `inbox/i<N>.md`, `reviews/r<N>.md`, `contracts/<name>.md` and `plan.md`.
Only `ws task` writes their front matter, each write a temporary file renamed over the target under a lock on the
task folder (`.lock`), and new numbers are taken by creating the file with O_EXCL.

Modules: `store` (where tasks are, the lock, the files and their numbers), `views` (the JSON objects of
doc/claude-code.md, "Tasks"), `actions` (every write), `cli` (the command line), `session` (what the hooks and
`ws claude` need: a fork's task, its start context), `diff` (an item's range as hunks, for the review page),
`asks` (the review page's questions to the explainer) and `worktrees` (the reviewer's worktrees at a range's head).
"""


class TaskError(Exception):
    """A refusal: `ws task` prints the message as it is, which names the command, and exits 1."""
