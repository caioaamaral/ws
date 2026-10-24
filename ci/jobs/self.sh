#!/usr/bin/env bash
# The pipeline itself (ci/): its scripts parse, every job is executable, and every line of `triggers` names jobs that
# exist.
set -uo pipefail
cd "$CI_DIR" || exit 1
status=0
# The layers the runner read (the tool's, the instance's, the workspace's own), else this folder alone.
IFS=: read -ra layers <<<"${CI_LAYERS:-$CI_DIR}"
others=()
for layer in "${layers[@]}"; do [[ $layer -ef $CI_DIR ]] || others+=("$layer"); done
for script in run jobs/*.sh lib/*.sh; do
  [[ -e $script ]] || continue
  bash -n "$script" || status=1
  [[ -x $script ]] || { echo "   $script is not executable"; status=1; }
done
for layer in "${others[@]}"; do
  for script in "$layer"/jobs/*.sh; do
    [[ -e $script ]] || continue
    bash -n "$script" || status=1
    [[ -x $script ]] || { echo "   $script is not executable"; status=1; }
  done
done
sh -n lib/fake-claude || status=1
for script in lib/*.py; do
  [[ -e $script ]] && { python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$script" ||
    status=1; }
done
# Every job a trigger line names exists in one of the layers.
has_job() { local layer; for layer in "${layers[@]}"; do [[ -f $layer/jobs/$1.sh ]] && return 0; done; return 1; }
lines=0
for layer in "${layers[@]}"; do
  file=$layer/triggers
  [[ -f $file ]] || continue
  while read -r glob jobs; do
    [[ -z $glob || $glob == \#* ]] && continue
    lines=$((lines + 1))
    [[ -n ${jobs%%#*} ]] || { echo "   $file: $glob names no job"; status=1; }
    for job in ${jobs%%#*}; do
      has_job "$job" || { echo "   $file: $glob names $job, which no layer's jobs/ holds"; status=1; }
    done
  done <"$file"
done
echo "   $(ls jobs/*.sh | wc -l) jobs, ${#layers[@]} layer(s), $lines trigger lines checked"

# The runner in a sandbox: a change list over 128 KiB (MAX_ARG_STRLEN) reaches its job, and a report's sandbox and
# results/ and metrics/raw/ (claude-metrics' copies) are not in it, while metrics/README.md and docs/metrics/ are.
# Kept in the environment, such a list made every command fail and the run say "all passed".
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/tool/ci/jobs" "$sandbox/w/.ws" "$sandbox/w/docs" "$sandbox/w/repports/p/r/sandbox" \
  "$sandbox/w/repports/p/r/results" "$sandbox/w/metrics/raw/docs/docs/a.trailer.md" \
  "$sandbox/w/docs/metrics"
cp run "$sandbox/tool/ci/" && ln -s "$WS_TOOL/lib" "$sandbox/tool/lib"
printf 'docs/*  probe\nrepports/*  probe\n*.md  probe\n' >"$sandbox/tool/ci/triggers"
printf '#!/usr/bin/env bash\ncp "$CHANGED_FILES_FILE" "$CI_DIR/../seen"\n' >"$sandbox/tool/ci/jobs/probe.sh"
chmod +x "$sandbox/tool/ci/jobs/probe.sh"
git config -f "$sandbox/w/.ws/config" workspace.name w
touch -d '1 hour ago' "$sandbox/since"
for i in $(seq 2000); do : >"$sandbox/w/docs/a-file-name-long-enough-to-fill-the-change-list-quickly-$i.txt"; done
: >"$sandbox/w/repports/p/r/run.sh"
: >"$sandbox/w/repports/p/r/sandbox/tool.sh"
: >"$sandbox/w/repports/p/r/results/out.sh"
: >"$sandbox/w/metrics/raw/docs/docs/a.trailer.md/t-h.md"
: >"$sandbox/w/metrics/README.md"
: >"$sandbox/w/docs/metrics/a.md"
out=$(XDG_STATE_HOME=$sandbox/state "$sandbox/tool/ci/run" -C "$sandbox/w" --since "$sandbox/since" 2>&1)
size=$(cd "$sandbox/w" && find docs repports -type f | wc -c)
if ((size <= 131072)); then
  echo "   runner: the sandbox's change list is only $size bytes"; status=1
elif [[ $out != *'all passed: probe'* ]]; then
  echo "   runner: a change list of $size bytes did not reach its job:"; sed 's/^/     /' <<<"$out"; status=1
elif [[ $(grep -c '^docs/\|^repports/' "$sandbox/tool/seen") != 2002 ]] || grep -q 'sandbox/\|results/\|^metrics/raw/' "$sandbox/tool/seen" ||
  ! grep -qx 'metrics/README.md' "$sandbox/tool/seen"; then
  echo "   runner: the change list holds $(grep -c '^docs/\|^repports/' "$sandbox/tool/seen") of the 2002 files, or a report's sandbox, results/ or metrics/raw/, or lacks metrics/README.md"
  status=1
else
  echo "   runner: a change list of $size bytes reached its job, a report's sandbox, results/ and metrics/raw/ left out, metrics/README.md kept"
fi

# The workspace's own triggers: a line of <workspace>/ci/triggers fires, a src/<package>/ line fires on a change
# inside that package (not in its .git, node_modules, build/ or what its git ignores; a package no line names is not
# searched), a line of the tool's
# (`*.md`) does not fire on a package's file, and --tooling reads neither.
w2=$sandbox/w2
mkdir -p "$w2/.ws" "$w2/ci/jobs" "$w2/notes" "$w2/src/pkg/lib" "$w2/src/pkg/node_modules" "$w2/src/pkg/build" \
  "$w2/src/pkg/dist" "$w2/src/other" "$w2/src/cat/a" "$w2/src/cat/b" "$w2/src/ext2"
git init -q "$w2/src/pkg" && echo dist/ >"$w2/src/pkg/.gitignore"
git config -f "$w2/.ws/config" workspace.name w2
printf 'notes/*    note\nsrc/pkg/*  pkg\nsrc/cat/a/*  cat\nsrc/@(ext1|ext2)/*  ext\n' >"$w2/ci/triggers"
for job in note pkg cat ext; do
  printf '#!/usr/bin/env bash\ncp "$CHANGED_FILES_FILE" "$WS_ROOT/../seen-%s"\n' "$job" >"$w2/ci/jobs/$job.sh"
  chmod +x "$w2/ci/jobs/$job.sh"
done
printf 'if [[ -e $WS_ROOT/../edit-during ]]; then touch "$WS_ROOT/notes/during.md"; fi\n' >>"$w2/ci/jobs/note.sh"
for file in notes/a.md src/pkg/lib/a.txt src/pkg/lib/README.md src/pkg/node_modules/x.js src/pkg/build/x.o \
  src/pkg/dist/y.js src/other/b.txt src/cat/b/z.c src/ext2/e.c; do
  : >"$w2/$file"
done
find "$w2" -exec touch -d '2 hours ago' {} +
w2_run() { XDG_STATE_HOME=$sandbox/state "$sandbox/tool/ci/run" "$@" --since "$sandbox/since" 2>&1; }

touch "$w2/notes/a.md"
out=$(w2_run -C "$w2")
if [[ $out != *'all passed: note probe' ]]; then
  echo "   runner: a change in notes/a.md did not run just the jobs note and probe:"; sed 's/^/     /' <<<"$out"
  status=1
else
  echo "   runner: a line of the workspace's ci/triggers runs its job, next to the tool's"
fi
out=$(cd "$sandbox" && XDG_STATE_HOME=$sandbox/state tool/ci/run -C w2 --since since 2>&1)
if [[ $out != *'all passed: note probe' ]]; then
  echo "   runner: a --since relative to the caller's folder did not find notes/a.md:"; sed 's/^/     /' <<<"$out"
  status=1
else
  echo "   runner: a --since relative to the caller's folder is read from there"
fi

touch -d '2 hours ago' "$w2/notes/a.md"
touch "$w2/src/pkg/lib/a.txt" "$w2/src/pkg/lib/README.md" "$w2/src/pkg/.git/HEAD" "$w2/src/pkg/node_modules/x.js" \
  "$w2/src/pkg/build/x.o" "$w2/src/pkg/dist/y.js" "$w2/src/other/b.txt" "$w2/src/cat/b/z.c" "$w2/src/ext2/e.c"
out=$(w2_run -C "$w2")
if [[ $out != *'all passed: ext pkg' ]]; then
  echo "   runner: changes in src/pkg and src/ext2 did not run just the jobs pkg and ext:"; sed 's/^/     /' <<<"$out"; status=1
elif [[ $(grep '^src/' "$sandbox/seen-pkg" | LC_ALL=C sort | paste -sd ' ') != 'src/ext2/e.c src/pkg/lib/README.md src/pkg/lib/a.txt' ]]; then
  echo "   runner: the change list under src/ is not just src/ext2/e.c, src/pkg/lib/a.txt and README.md:"
  sed 's/^/     /' "$sandbox/seen-pkg"; status=1
else
  echo "   runner: a change inside src/pkg runs the job of src/pkg/* alone (not the tool's *.md), its .git,"
  echo "   node_modules, build/, ignored dist/ and src/other left out; src/@(ext1|ext2)/* runs on src/ext2,"
  echo "   src/cat/a/* searches src/cat/a, not src/cat/b"
fi

# A file deleted from a package leaves nothing newer: the stamp's list of the package's files finds it.
w2_stamped() { XDG_STATE_HOME=$sandbox/state-w2 "$sandbox/tool/ci/run" -C "$w2" 2>&1; }
w2_stamped >/dev/null   # no stamp: every job, then the stamp
w2_stamped >/dev/null   # nothing changed: the package files listed
rm "$w2/src/pkg/lib/a.txt"
out=$(w2_stamped)
if [[ $out != *'all passed: pkg' ]]; then
  echo "   runner: a file deleted from src/pkg did not run the job pkg:"; sed 's/^/     /' <<<"$out"; status=1
else
  echo "   runner: a file deleted from src/pkg runs the job of src/pkg/*"
fi

# A file edited while a job runs counts at the next run: the stamp has the time the run started.
w2_during() { XDG_STATE_HOME=$sandbox/state-during "$sandbox/tool/ci/run" -C "$w2" 2>&1; }
: >"$sandbox/edit-during"
w2_during >/dev/null   # no stamp: every job, and the job note edits notes/during.md
rm "$sandbox/edit-during"
out=$(w2_during)
if [[ $out != *'all passed: note probe' ]]; then
  echo "   runner: a file edited while a job ran was not counted at the next run:"; sed 's/^/     /' <<<"$out"
  status=1
else
  echo "   runner: a file edited while a job runs counts at the next run"
fi

# --tooling: a tool's line that is not ~ws/ (here one that would match ~ws/ci/run) is not read, nor the workspace.
printf '?ws/ci/*  wide\n' >>"$sandbox/tool/ci/triggers"
printf '#!/usr/bin/env bash\n' >"$sandbox/tool/ci/jobs/wide.sh"
chmod +x "$sandbox/tool/ci/jobs/wide.sh"
touch "$w2/notes/a.md"
out=$(w2_run --tooling -C "$w2")
if [[ $out != *'nothing changed since the last passing run'* ]]; then
  echo "   runner: --tooling read a line that is not ~ws/, or the workspace's triggers:"; sed 's/^/     /' <<<"$out"
  status=1
else
  echo "   runner: --tooling reads only the tool's ~ws/ lines, neither the workspace's triggers nor its packages"
fi

# The layers: `ws ci` finds the tool's, the instance's (the one that lists the workspace) and the workspace's own, in
# that order; an isolated or unlisted workspace has no instance layer, the instance is its own, and a ci/ that is a
# link is never one. The runner then takes a job from the most specific layer that has it, and only the workspace's
# own trigger lines match a file under src/.
inst=$sandbox/inst
mkdir -p "$sandbox/home" "$inst/.ws" "$inst/ci/jobs" "$inst/pkg/ci/jobs"
for w in w3 w4 w5 w6; do mkdir -p "$inst/$w/.ws" "$inst/$w/ci/jobs"; git config -f "$inst/$w/.ws/config" workspace.name "$w"; done
rm -r "$inst/w6/ci" && ln -s ../pkg/ci "$inst/w6/ci"
git config -f "$inst/.ws/config" workspace.name inst
git config -f "$inst/.ws/config" workspace.kind instance
for w in w3 w4 w6; do git config -f "$inst/.ws/config" "workspace.$w.path" "$w"; done
git config -f "$inst/w4/.ws/config" workspace.isolated true
layers_of() {
  env -u WS_TARGET -u WS_ACTIVE -u CLAUDE_PROJECT_DIR -u XDG_CONFIG_HOME HOME="$sandbox/home" WS_HOME="$inst" \
    "$WS_TOOL/bin/ws" -C "$1" ci "${@:2}" --list 2>&1 | sed -n 's/^layer: //p' | sed "s|^$WS_TOOL/ci\$|tool|; s|^$inst/||" |
    paste -sd ' '
}
layers_ok=1
for case in 'w3=tool ci w3/ci' 'w4=tool w4/ci' "$inst/w5=tool w5/ci" 'inst=tool ci' 'w6=tool ci' 'w3 --tooling=tool'; do
  args=${case%%=*} want=${case#*=}
  # shellcheck disable=SC2086  # the case's words: a workspace, then maybe --tooling
  got=$(layers_of $args)
  if [[ $got != "$want" ]]; then
    echo "   layers: ws -C $args ci gives '$got', not '$want'"; status=1; layers_ok=0
  fi
done
((layers_ok)) && echo "   layers: the tool's, the listing instance's, the workspace's own; none for an isolated or" &&
  echo "   unlisted workspace, the instance its own, a linked ci/ none, --tooling the tool's alone"

for layer in "$sandbox/tool/ci" "$inst/ci" "$inst/w3/ci"; do
  printf '#!/usr/bin/env bash\necho %s >>"%s/clash-ran"\n' "${layer#"$sandbox"/}" "$sandbox" >"$layer/jobs/clash.sh"
  chmod +x "$layer/jobs/clash.sh"
done
printf '#!/usr/bin/env bash\necho inst >>"%s/inst-ran"\n' "$sandbox" >"$inst/ci/jobs/inst.sh"
chmod +x "$inst/ci/jobs/inst.sh"
printf 'notes/*  inst\nsrc/*  inst\n' >"$inst/ci/triggers"
printf 'src/pkg/*  clash\n' >"$inst/w3/ci/triggers"
mkdir -p "$inst/w3/notes" "$inst/w3/src/pkg"
: >"$inst/w3/notes/n.md"; : >"$inst/w3/src/pkg/f.c"
find "$inst/w3" -exec touch -d '2 hours ago' {} +
inst_run() {
  rm -f "$sandbox/clash-ran" "$sandbox/inst-ran"
  HOME=$sandbox/home WS_HOME=$inst XDG_STATE_HOME=$sandbox/state-inst WS_CI_LAYERS=$1 "$sandbox/tool/ci/run" \
    "${@:2}" 2>&1
}
three=$sandbox/tool/ci:$inst/ci:$inst/w3/ci
out=$(inst_run "$three" -C "$inst/w3" clash inst)
if [[ $out != *'all passed: clash inst'* || $(cat "$sandbox/clash-ran") != inst/w3/ci || ! -e $sandbox/inst-ran ]]; then
  echo "   layers: the workspace's clash and the instance's inst did not run:"; sed 's/^/     /' <<<"$out"; status=1
elif { out=$(inst_run "$sandbox/tool/ci:$inst/ci" -C "$inst" clash); [[ $(cat "$sandbox/clash-ran" 2>/dev/null) != inst/ci ]]; }; then
  echo "   layers: on the instance, the tool's clash ran instead of the instance's:"; sed 's/^/     /' <<<"$out"; status=1
else
  echo "   layers: a job of the same name runs from the most specific layer (the workspace's, else the instance's)"
fi
touch "$inst/w3/src/pkg/f.c"
out=$(inst_run "$three" -C "$inst/w3" --since "$sandbox/since")
if [[ $out != *'all passed: clash'* || -e $sandbox/inst-ran ]]; then
  echo "   layers: a change in src/pkg ran the instance's src/* line, or not the workspace's:"; sed 's/^/     /' <<<"$out"
  status=1
elif touch -d '2 hours ago' "$inst/w3/src/pkg/f.c" && touch "$inst/w3/notes/n.md" &&
  { out=$(inst_run "$three" -C "$inst/w3" --since "$sandbox/since"); [[ $out != *'all passed: inst'* ]]; }; then
  echo "   layers: a change in notes/ did not run the instance's line notes/*:"; sed 's/^/     /' <<<"$out"; status=1
else
  echo "   layers: the instance's trigger lines fire on the workspace's files, never on one under src/"
fi
exit $status
