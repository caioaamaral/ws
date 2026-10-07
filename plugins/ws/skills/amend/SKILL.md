---
name: amend
description: Fold a change into an older commit of a package repository of a workspace under ~/ws (`$WS_ROOT/src/<package>`), optionally rewording it, and rebuild the commits after it. Use whenever a fix, review remark or lint finding belongs in an earlier commit of the branch rather than a new one, when a past commit message must be reworded, or when the user says "squash this into", "fixup", "amend that commit" or "rewrite the history".
---

# Amend a past commit

Paths below are relative to the workspace root, the folder holding `.ws/config` where sessions start; run from
there. `$WS_ROOT` is that folder's absolute path (set by `ws activate` or `ws exec`; if it is empty, write the path,
which `ws config workspace.root` prints).

`~/ws/scripts/git/amend-commit.sh` does it in one step: it commits the change as a `fixup!`/`amend!` commit,
runs `git rebase -i --autosquash` without an editor, checks the final tree is the one expected, and prints the old
and new hash of every rewritten commit. It never pushes.

```sh
A=~/ws/scripts/git/amend-commit.sh
$A -C src/<pkg> --commit <sha>                               # fold the staged changes into <sha>
$A -C src/<pkg> --commit <sha> --diff change.diff            # fold a patch (or --diff - for stdin)
$A -C src/<pkg> --commit <sha> -m "feat: new subject"        # only reword (--message <file> or - for long ones)
$A -C src/<pkg> --commit <sha> --diff change.diff --message msg.txt --exec 'source "$WS_ROOT"/env.sh && amake -n <pkg>'
```

## Before

1. Find the commit: `git -C src/<pkg> log --oneline <base>..HEAD`, and check that the change really belongs there
   (it touches what that commit introduced).
2. Leave nothing else in the working tree: the script refuses unstaged changes, staged changes together with
   `--diff`, a detached HEAD, a rebase or merge in progress, a commit that is not an ancestor of HEAD, and merge
   commits after it.
3. A new message follows the commit message style in memory (short conventional commit). Put it in a file in the
   session scratchpad when it has a body.

## Building every commit

Pass `--exec` with a build (`'source "$WS_ROOT"/env.sh && amake -n <pkg>'`, see the `autoproj:build` skill) when each
commit must stay buildable, for example after the `split-history-by-module` workflow. A failing build stops the
rebase like a conflict does.

## When it fails

On a conflict, a commit that becomes empty, a failing `--exec` or an unexpected final tree, the script aborts the
rebase and puts the branch back where it was, with the staged changes staged again. Read the conflict it printed;
the change usually depends on a later commit, so either fold it into that later commit or split it. The script
never leaves a rebase half done, so there is nothing to resolve by hand.

The original HEAD is always kept in `refs/amend-backup/<timestamp>` (`git for-each-ref refs/amend-backup`). Undo
with `git reset --hard refs/amend-backup/<timestamp>`; delete old backups with `git update-ref -d <ref>` once the
user is happy.

## After

- Show the user the old to new hash list and the `range-diff` summary the script printed; `!` marks the commits
  whose content or message changed, `=` the ones only rebased.
- Rebuild and test the tip (`autoproj:build`, `autoproj:test`) unless `--exec` already did.
- Never push unless the user asks. When asked, push with a lease on the commit the remote is known to have, so a
  push someone else made in between is not overwritten:

  ```sh
  git -C src/<pkg> push --force-with-lease=<branch>:<sha-on-remote> autobuild <branch>
  ```

  The script prints this command with the upstream's hash when the branch has one. Never use plain `--force`.
