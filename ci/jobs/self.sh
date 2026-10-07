#!/usr/bin/env bash
# The pipeline itself (ci/): its scripts parse, every job is executable, and every line of `triggers` names jobs that
# exist.
set -uo pipefail
cd "$CI_DIR" || exit 1
status=0
for script in run jobs/*.sh lib/*.sh "$WS_ROOT"/ci/jobs/*.sh; do
  [[ -e $script ]] || continue
  bash -n "$script" || status=1
  [[ -x $script ]] || { echo "   $script is not executable"; status=1; }
done
sh -n lib/fake-claude || status=1
for script in lib/*.py; do
  [[ -e $script ]] && { python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$script" ||
    status=1; }
done
lines=0
while read -r glob jobs; do
  [[ -z $glob || $glob == \#* ]] && continue
  lines=$((lines + 1))
  [[ -n ${jobs%%#*} ]] || { echo "   triggers: $glob names no job"; status=1; }
  for job in ${jobs%%#*}; do
    [[ -f jobs/$job.sh || -f $WS_ROOT/ci/jobs/$job.sh ]] || { echo "   triggers: $glob names $job, which has no jobs/$job.sh"; status=1; }
  done
done <triggers
echo "   $(ls jobs/*.sh | wc -l) jobs, $lines trigger lines checked"

# The runner in a sandbox: a change list over 128 KiB (MAX_ARG_STRLEN) reaches its job, and a report's sandbox and
# results/ are not in it. Kept in the environment, such a list made every command fail and the run say "all passed".
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/tool/ci/jobs" "$sandbox/w/.ws" "$sandbox/w/docs" "$sandbox/w/repports/p/r/sandbox" \
  "$sandbox/w/repports/p/r/results"
cp run "$sandbox/tool/ci/" && ln -s "$WS_TOOL/lib" "$sandbox/tool/lib"
printf 'docs/*  probe\nrepports/*  probe\n' >"$sandbox/tool/ci/triggers"
printf '#!/usr/bin/env bash\ncp "$CHANGED_FILES_FILE" "$CI_DIR/../seen"\n' >"$sandbox/tool/ci/jobs/probe.sh"
chmod +x "$sandbox/tool/ci/jobs/probe.sh"
git config -f "$sandbox/w/.ws/config" workspace.name w
touch -d '1 hour ago' "$sandbox/since"
for i in $(seq 2000); do : >"$sandbox/w/docs/a-file-name-long-enough-to-fill-the-change-list-quickly-$i.txt"; done
: >"$sandbox/w/repports/p/r/run.sh"
: >"$sandbox/w/repports/p/r/sandbox/tool.sh"
: >"$sandbox/w/repports/p/r/results/out.sh"
out=$(XDG_STATE_HOME=$sandbox/state "$sandbox/tool/ci/run" -C "$sandbox/w" --since "$sandbox/since" 2>&1)
size=$(cd "$sandbox/w" && find docs repports -type f | wc -c)
if ((size <= 131072)); then
  echo "   runner: the sandbox's change list is only $size bytes"; status=1
elif [[ $out != *'all passed: probe'* ]]; then
  echo "   runner: a change list of $size bytes did not reach its job:"; sed 's/^/     /' <<<"$out"; status=1
elif [[ $(grep -c '^docs/\|^repports/' "$sandbox/tool/seen") != 2001 ]] || grep -q 'sandbox/\|results/' "$sandbox/tool/seen"; then
  echo "   runner: the change list holds $(grep -c '^docs/\|^repports/' "$sandbox/tool/seen") of the 2001 files, or a report's sandbox or results/"
  status=1
else
  echo "   runner: a change list of $size bytes reached its job, a report's sandbox and results/ left out"
fi
exit $status
