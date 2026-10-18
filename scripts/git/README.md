# git

Git helpers for the package repositories of the workspaces.

- **`amend-commit.sh`:** folds a change into an older commit of the current branch and rebuilds the commits after
  it, optionally with a new message for that commit. It never pushes. Used by the skill `ws:amend`, which says when a
  fix belongs in an earlier commit.

```sh
git/amend-commit.sh -C src/<package> --commit <sha>              # fold the staged changes into <sha>
git/amend-commit.sh -C src/<package> --commit <sha> -m "fix: ..."  # reword <sha>
git/amend-commit.sh ... --exec "amake <package>"                   # build each rebuilt commit
```

`--help` lists every option.
