---
name: pr-review
description: Review a pull request of a package of a workspace under ~/ws, the way the user wants it tracked on GitHub - an independent review, the findings checked and posted on the PR; with the whole review cycle asked for, each finding also fixed and folded into its commit, the branch pushed, then a comment mapping each finding to its fix and test. Use whenever the user asks to review a PR, "apply the review cycle", "review and fix", or opens a PR of their package and wants it reviewed, even if they only say "review it".
---

# The review cycle of a pull request

The user wants each review of a pull request on the pull request itself, as tracking evidence: the findings, then
which fix answers each. The cycle has six steps. A request only to review ("review it", "review #12") stops after
step 4. A request for the whole cycle ("apply the review cycle", "review and fix") is the word to fix, fold and
force-push that PR's branch, never to merge it.

Paths are relative to the workspace root (the folder holding `.ws/config`). The package is a repository of its own,
`src/<package>`, with its branches in worktrees `scratchpads/<package>/<branch>/`. Every `gh` command names the
repository (`-R <owner>/<repo>`), and every `git` command its folder (`git -C <dir>`).

## 1. Pin what is reviewed

- The PR, its head and its base:
  `gh pr view <n> -R <owner>/<repo> --json headRefOid,headRefName,headRepositoryOwner,baseRefName,title,body`.
- The worktree checked out at that head, with the base fetched (`git -C <worktree> fetch origin <baseRefName>`).
  The range is `<base>..<head>` where `<base>` is `git -C <worktree> merge-base origin/<baseRefName> <head>`: the
  base's tip would also show the base's later commits, as if the PR reverted them.
- A review run from the workspace's folder reviews the workspace's own repository, not the PR: name the worktree
  and the range explicitly.

## 2. An independent review

Start a fresh agent (`general-purpose`, in the background), read-only, given the code, not your opinion of it:

- the PR's link, the worktree, the range, and the commands that run its tests and checks (with what they must
  never touch: the real `HOME`, settings, services);
- what to look for: wrong behaviour on edge inputs, error paths, what happens to users or machines set up before the
  change, docs that disagree with the code, tests that would pass with the code wrong, and what fits the package
  (for a shell tool: `set -e`, quoting; for a UI: states and focus);
- what to report: per finding, the file and line, the defect in one sentence, a concrete failure (inputs or state,
  then the wrong result), and whether it was reproduced or inferred; most severe first; what was checked and found
  fine.

Do not hand it your conclusions or a list of suspected bugs: a reviewer handed a hypothesis tends to confirm it.

## 3. Check each finding

Read the code at each finding, run the tests, and reproduce what can be reproduced. Drop a finding that does not
hold; keep an inferred one marked as inferred. Nothing goes on the PR unchecked.

## 4. Post the review

`gh pr review <n> -R <owner>/<repo> --comment --body-file <file>`, the file in the session's scratchpad:

```markdown
## Review

Read against `<base>`..`<head>`; <the tests> pass. <Verdict: ready, or which findings come first.>

1. **<The defect, as a claim>** ([`<file>`](https://github.com/<owner>/<repo>/blob/<head>/<file>), `<function>`).
   <The failure: inputs, then the wrong result; reproduced or inferred.> Fix: <the change>.
2. ...

**Tests that would pass with the code wrong:** ...

**Docs:** ...

Checked and fine: ...
```

Links are pinned to the reviewed head, so they keep pointing at the reviewed lines after the fix. A review with no
findings says so, with what was checked, and ends the cycle. A finding on one line may go as an inline comment
instead:
`gh api repos/<owner>/<repo>/pulls/<n>/comments -f body=<text> -f commit_id=<head> -f path=<file> -F line=<n>`,
replied to once fixed.

## 5. Fix, fold, push

Only with the whole cycle asked for (see the top).

- One fix per finding, with the test that would have caught it when one can; a docs change or a finding declined
  (say why) needs none. Then the package's whole check (for `ws`: `ci/run --tooling --all`).
- Fold each fix into the PR's commit that added or last changed what it fixes, not on top (skill `ws:amend`; find
  it with `git -C <worktree> log --format=%h <base>..HEAD -- <file>`, never a commit of the base). The final tree
  must be the one tested.
- Push to the head's repository (`headRepositoryOwner`; `origin` when it is the base's), with a lease on the head
  that was reviewed:
  `git -C <worktree> push --force-with-lease=<branch>:<reviewed head> <remote> <branch>`. Never plain `--force`.
  A PR from a fork you cannot push to stops after step 4.
- A lease that fails means someone pushed in between: fetch, look at what moved, and ask the user before going on.

## 6. Map each finding to its fix

`gh pr comment <n> -R <owner>/<repo> --body-file <file>`:

```markdown
## Fixes

Each finding of the review, folded into <commit(s)>, now [`<new head>`](https://github.com/<owner>/<repo>/commit/<new head>) (was `<reviewed head>`); <the checks> pass.

| # | Finding | Fix | Test |
| --- | --- | --- | --- |
| 1 | ... | ... | ... (or: none, docs only; declined: why) |
```

Then bring the PR's description up to date (commit hashes, what changed): from its current body
(`gh pr view <n> -R <owner>/<repo> --json body`), saved with `gh pr edit <n> -R <owner>/<repo> --body-file <file>`.
Where the workspace still keeps the PR's draft (`prs/<package>/<branch>.md`), update it the same way.

## Rules

- No attribution to Claude or an AI anywhere: review, comments, commits, description.
- Text pushed to GitHub names nothing outside the package: no workspace plan, issue, report or session.
- The merge is the user's. After the cycle, tell them the PR, the findings and the new head.
