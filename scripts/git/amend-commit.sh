#!/usr/bin/env bash
# Folds a change into an older commit of the current branch and rebuilds the commits after it,
# optionally replacing that commit's message. Never pushes.
#
# Usage: git/amend-commit.sh [-C REPO] --commit SHA [--diff FILE|-] [--message FILE|- | -m TEXT] [--exec CMD]
#   -C REPO          run in this repository (default: the current directory)
#   --commit SHA     the commit to change: an ancestor of HEAD, with no merge commits after it
#   --diff FILE|-    the patch to fold in (- reads stdin); without it, the staged changes are folded in
#   --message FILE|- the new message of SHA (- reads stdin)
#   -m TEXT          the new message of SHA, given inline
#   --exec CMD       run CMD after each rebuilt commit (git rebase --exec), for example a build
# At least one of a diff, staged changes or a message is needed. The original HEAD is kept in
# refs/amend-backup/<timestamp>. Exits 1 when it refuses or fails (HEAD is then restored), 2 on bad usage.

set -euo pipefail

name=amend-commit
repo=""
commit=""
diff_arg=""
message_arg=""
message_text=""
has_message=false
exec_cmd=""

usage_error() { echo "$name: $1 (see --help)" >&2; exit 2; }
refuse() { echo "$name: $1" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case $1 in
    -C) repo=${2:?"-C needs a value"}; shift 2 ;;
    --commit) commit=${2:?"--commit needs a value"}; shift 2 ;;
    --diff) diff_arg=${2:?"--diff needs a value"}; shift 2 ;;
    --message) message_arg=${2:?"--message needs a value"}; has_message=true; shift 2 ;;
    -m) message_text=${2:?"-m needs a value"}; has_message=true; shift 2 ;;
    --exec) exec_cmd=${2:?"--exec needs a value"}; shift 2 ;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) usage_error "unknown argument $1" ;;
  esac
done

[[ -n $commit ]] || usage_error "--commit is required"
[[ -n $message_arg && -n $message_text ]] && usage_error "give --message or -m, not both"
[[ $diff_arg == - && $message_arg == - ]] && usage_error "--diff and --message cannot both read stdin"

[[ -n $repo ]] && cd "$repo"
git rev-parse --git-dir > /dev/null 2>&1 || refuse "not a git repository: $(pwd)"
cd "$(git rev-parse --show-toplevel)"

work=$(mktemp -d "${TMPDIR:-/tmp}/$name.XXXXXX")
trap 'rm -rf "$work"' EXIT

# Inputs are read before any check so that stdin is consumed once.
diff_file=""
if [[ -n $diff_arg ]]; then
  diff_file=$work/change.diff
  if [[ $diff_arg == - ]]; then cat > "$diff_file"; else cp "$diff_arg" "$diff_file"; fi
  [[ -s $diff_file ]] || refuse "the diff is empty"
fi
message_file=""
if $has_message; then
  message_file=$work/message
  if [[ -n $message_text ]]; then
    printf '%s\n' "$message_text" > "$message_file"
  elif [[ $message_arg == - ]]; then
    cat > "$message_file"
  else
    cp "$message_arg" "$message_file"
  fi
  [[ -n $(git stripspace < "$message_file") ]] || refuse "the message is empty"
fi

# Refusals: nothing has been changed yet.
for state in rebase-merge rebase-apply MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do
  [[ -e $(git rev-parse --git-path "$state") ]] && refuse "a rebase, merge, cherry-pick or revert is in progress ($state)"
done
branch=$(git symbolic-ref --quiet --short HEAD) || refuse "HEAD is detached; check out the branch to change"
target=$(git rev-parse --verify --quiet "$commit^{commit}") || refuse "unknown commit: $commit"
git merge-base --is-ancestor "$target" HEAD || refuse "$commit is not an ancestor of HEAD ($branch)"
parents=$(git rev-list --parents -n 1 "$target" | wc -w)
[[ $parents -le 2 ]] || refuse "$commit is a merge commit"
[[ -z $(git rev-list --merges "$target..HEAD") ]] || refuse "there are merge commits between $commit and HEAD"

has_unstaged=false
has_staged=false
git diff --quiet || has_unstaged=true
git diff --cached --quiet || has_staged=true
$has_unstaged && refuse "the working tree has unstaged changes; commit or stash them first"
if [[ -n $diff_file ]]; then
  $has_staged && refuse "there are staged changes and a --diff; unstage them or drop --diff to fold them in"
  mode=diff
elif $has_staged; then
  mode=staged
elif $has_message; then
  mode=reword
else
  usage_error "nothing to do: no --diff, no staged changes and no message"
fi

if [[ $parents -eq 1 ]]; then
  base_args=(--root)
  old_range=$(git rev-parse HEAD)
else
  base=$(git rev-parse "$target^")
  base_args=("$base")
  old_range="$base..$(git rev-parse HEAD)"
fi

if [[ $mode == diff ]]; then
  git apply --index --check "$diff_file" || refuse "the diff does not apply on HEAD"
fi

orig_head=$(git rev-parse HEAD)
backup=refs/amend-backup/$(date +%Y%m%dT%H%M%S)
git show-ref --quiet --verify "$backup" && backup=$backup-$$
git update-ref "$backup" "$orig_head"
fixup_head=""

restore() {
  echo "$name: $1" >&2
  local git_dir
  git_dir=$(git rev-parse --git-dir)
  if [[ -d $git_dir/rebase-merge || -d $git_dir/rebase-apply ]]; then
    git rebase --abort || true
  fi
  if [[ $mode == staged && -n $fixup_head ]]; then
    git reset -q --hard "$fixup_head"
    git reset -q --soft "$orig_head"
  else
    git reset -q --hard "$orig_head"
  fi
  echo "$name: restored $branch to $(git rev-parse --short "$orig_head") (also kept in $backup)" >&2
  [[ $mode == staged ]] && echo "$name: the staged changes are staged again" >&2
  exit 1
}

if [[ $mode == diff ]]; then
  git apply --index "$diff_file" || restore "git apply failed"
fi

# The new message replaces the body of the fixup commit's template; its first line
# (amend! <subject>) is what --autosquash matches.
editor=$work/editor
cat > "$editor" << EOF
#!/usr/bin/env bash
set -euo pipefail
{ head -n 1 "\$1"; echo; cat "$message_file"; } > "$work/edited"
mv "$work/edited" "\$1"
EOF
chmod +x "$editor"

case $mode in
  diff|staged)
    if $has_message; then
      GIT_EDITOR=$editor git commit -q --no-verify --fixup="amend:$target" || restore "git commit failed"
    else
      git commit -q --no-verify --fixup="$target" || restore "git commit failed"
    fi
    ;;
  reword)
    GIT_EDITOR=$editor git commit -q --no-verify --fixup="reword:$target" || restore "git commit failed"
    ;;
esac
fixup_head=$(git rev-parse HEAD)
expected_tree=$(git rev-parse "HEAD^{tree}")

rebase_args=(-i --autosquash)
[[ -n $exec_cmd ]] && rebase_args+=(--exec "$exec_cmd")
GIT_SEQUENCE_EDITOR=: git rebase "${rebase_args[@]}" "${base_args[@]}" \
  || restore "the rebase stopped (conflict, a commit became empty, or --exec failed); nothing was changed"

[[ $(git rev-parse "HEAD^{tree}") == "$expected_tree" ]] \
  || restore "the rebuilt branch does not have the expected tree"

count=$(git rev-list --count "$old_range")
new_target=$(git rev-parse "HEAD~$((count - 1))")
if $has_message && [[ $(git log -1 --format=%B "$new_target" | git stripspace) != $(git stripspace < "$message_file") ]]; then
  echo "$name: warning: the message of $(git rev-parse --short "$new_target") differs from the one given" >&2
fi

if [[ $parents -eq 1 ]]; then new_range=$(git rev-parse HEAD); else new_range="$base..HEAD"; fi
echo "$branch: $(git rev-parse --short "$orig_head") -> $(git rev-parse --short HEAD)"
paste -d ' ' <(git rev-list --reverse "$old_range" | cut -c1-12) \
  <(git log --reverse --format='%h %s' --abbrev=12 "$new_range") | sed 's/ / -> /'
echo
if [[ $parents -eq 1 ]]; then
  git --no-pager range-diff --no-color -s "$orig_head...HEAD"
else
  git --no-pager range-diff --no-color -s "$base" "$orig_head" HEAD
fi
echo
echo "Old HEAD kept in $backup (undo: git reset --hard $backup; drop it: git update-ref -d $backup)."
if upstream=$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2> /dev/null); then
  remote=${upstream%%/*}
  echo "Nothing was pushed. To push: git push --force-with-lease=$branch:$(git rev-parse '@{upstream}') $remote $branch"
else
  echo "Nothing was pushed; $branch has no upstream."
fi
