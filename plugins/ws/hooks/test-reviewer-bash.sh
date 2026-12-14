#!/usr/bin/env bash
# Feeds sample commands to reviewer-bash.py as the reviewer subagent and checks its decision: PASS or BLOCK; and that
# every other session and subagent passes whatever it runs.
hook=$(dirname "$0")/reviewer-bash.py
failed=0
check() {  # check <expected> <command> [<agent_type>] [<cwd>]
  local expected=$1 command=$2 agent=${3-ws:reviewer} cwd=${4-$w} rc got
  jq -n --arg c "$command" --arg a "$agent" --arg d "$cwd" \
    '{tool_input: {command: $c}, cwd: $d} + (if $a == "" then {} else {agent_type: $a} end)' |
    "$hook" 2>/dev/null
  rc=$?
  got=$([[ $rc == 2 ]] && echo BLOCK || echo PASS)
  [[ $got == "$expected" ]] || { echo "FAIL: expected $expected, got $got: $command (${agent:-main}, in $cwd)"; failed=1; }
}
# A made-up workspace with three review worktrees as ws task review prepare leaves them (a .git file, the marker in
# the git folder it names) and a folder named like one without a marker.
w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
review() {  # review <name> <test command> <cwd>: a prepared review worktree
  local top=$w/scratchpads/renderer/$1 admin=$w/src/renderer/.git/worktrees/$1
  mkdir -p "$top/test/vscode" "$admin"
  echo "gitdir: $admin" >"$top/.git"
  jq -n --arg c "$2" --arg d "$3" '{task: "renderer/bridge", test: {command: $c, cwd: $d}}' >"$admin/ws-review.json"
}
node=$w/scratchpads/renderer/wt-review-bridge-s1-aaaa1111
review wt-review-bridge-s1-aaaa1111 'npm ci --ignore-scripts && node esbuild.mjs && npm test && XVFB_ENV=/opt/x/env.sh test/vscode/xvfb.sh npm run test:vscode' "$node"
own=$w/scratchpads/renderer/wt-review-bridge-s2-bbbb2222
review wt-review-bridge-s2-bbbb2222 './scripts/check.sh --all' "$own"
rooted=$w/scratchpads/renderer/wt-review-bridge-s3-cccc3333
review wt-review-bridge-s3-cccc3333 "tools/lint $rooted/src" "$w"
fake=$w/scratchpads/renderer/wt-review-bridge-s4-dddd4444
mkdir -p "$fake"
# builds and tests
check PASS 'pytest -q tests'
check PASS 'cd src/renderer && python3 -m pytest -q 2>&1 | tail -5'
check PASS 'uv run --quiet --project src/renderer --extra test pytest -q'
check PASS 'uv run python -m unittest discover -s tests'
check PASS 'colcon test --packages-select renderer && colcon test-result --verbose'
check PASS 'capsule --mem 4G colcon build --packages-select renderer'
check PASS 'timeout 300 g++ -std=c++17 -I include src/points.cpp test/test_points.cpp -lgtest -lgtest_main -pthread -o /tmp/t && /tmp/t'
check PASS 'cmake --build build && ctest --test-dir build --output-on-failure'
check PASS 'amake renderer'
check PASS 'autoproj test enable renderer'
check PASS 'QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest test 2>/dev/null'
check PASS 'ws -C /w ci renderer'
# the task and git, reading
check PASS 'ws task show "$WS_TASK" --json'
check PASS "ws task review add \"\$WS_TASK\" --subtask s1 --range src/r@a..b --verdict pass --finding '{\"issue\": \"x > y\"}'"
check PASS $'ws task review add t --subtask s1 --range a..b --verdict changes --text - <<\'EOF\'\nThe loop > the end; rm -rf /\nEOF'
check PASS $'ws task review add t --subtask s1 --range a..b --verdict changes \\\n  --criterion a1=unmet \\\n  --finding \'{"severity": "low"}\''
check BLOCK $'pytest \\\n  ; rm -rf src'
check PASS 'git -C src/renderer diff abc123..def456 -- src/points.cpp'
check PASS 'git -C src/renderer log --oneline abc..def && git -C src/renderer rev-parse HEAD'
check PASS 'grep -rn "stride" src/renderer | head -20'
check PASS 'find src/renderer -name "*.cpp" -newer x'
check PASS 'sed -n 1,40p src/renderer/points.cpp'
# refused
check BLOCK 'git -C src/renderer checkout def456'
check BLOCK 'git -C src/renderer commit -am fix'
check BLOCK 'git -C src/renderer log --output=/tmp/x'
check BLOCK 'sed -i s/a/b/ src/renderer/points.cpp'
check BLOCK 'echo fixed > src/renderer/points.cpp'
check BLOCK 'cat a >> b'
check BLOCK 'pytest | tee log.txt'
check BLOCK 'python3 -c "open(\"x\", \"w\")"'
check BLOCK 'python3 fix.py'
check BLOCK 'bash -c "pytest"'
check BLOCK 'pytest $(rm -rf src)'
check BLOCK 'pytest `touch x`'
check BLOCK 'rm -rf src/renderer/build'
check BLOCK 'find src -name "*.o" -delete'
check BLOCK 'ws task inbox approve t i1'
check BLOCK 'ws claude fork robots-sim x'
check BLOCK 'cp a b'
check BLOCK 'npm test'
# in a review worktree: the test command its marker records, whole or a step at a time, from its folder
check PASS "ws task review prepare \"\$WS_TASK\" s1 --range src/renderer@a..b --json"
check PASS 'ws task review prepare renderer/bridge --clean'
check PASS "cd $node && npm ci --ignore-scripts && node esbuild.mjs && npm test && XVFB_ENV=/opt/x/env.sh test/vscode/xvfb.sh npm run test:vscode"
check PASS "cd $node && npm ci --ignore-scripts && node esbuild.mjs"
check PASS 'npm ci --ignore-scripts' ws:reviewer "$node"
check PASS 'node esbuild.mjs' ws:reviewer "$node"
check PASS 'npm test 2>&1 | tail -20' ws:reviewer "$node"
check PASS 'capsule --mem 8G node esbuild.mjs' ws:reviewer "$node"
check PASS 'XVFB_ENV=/opt/x/env.sh capsule --mem 8G --display none test/vscode/xvfb.sh npm run test:vscode' ws:reviewer "$node"
check PASS "cd $w/scratchpads/renderer && cd wt-review-bridge-s1-aaaa1111 && npm test"
check PASS "cd $own && ./scripts/check.sh --all"
check PASS './scripts/check.sh --all' ws:reviewer "$own"
check PASS "cd $w && tools/lint $rooted/src"
check PASS "tools/lint $rooted/src" ws:reviewer "$w"
check BLOCK "cd $own && ./scripts/check.sh --fix"
check BLOCK './scripts/check.sh --all' ws:reviewer "$node"
check BLOCK "tools/lint $rooted/src; rm -rf $w"
check BLOCK "tools/lint $rooted/src" ws:reviewer "$rooted"
check BLOCK 'npm install left-pad' ws:reviewer "$node"
check BLOCK 'npm ci' ws:reviewer "$node"
check BLOCK 'npm run build' ws:reviewer "$node"
check BLOCK 'npm run test:vscode' ws:reviewer "$node"
check BLOCK 'node -e 1' ws:reviewer "$node"
check BLOCK 'npx eslint --fix .' ws:reviewer "$node"
check BLOCK 'test/vscode/xvfb.sh rm -rf out' ws:reviewer "$node"
check BLOCK 'npm test > log' ws:reviewer "$node"
check BLOCK "cd $node && cd .. && npm test"
check BLOCK 'npm test' ws:reviewer "$fake"
check BLOCK 'node esbuild.mjs' ws:reviewer "$fake"
check BLOCK 'capsule npm test' ws:reviewer "$w"
check BLOCK 'node -e 1' ws:reviewer "$w/src/renderer"
check BLOCK "npm --prefix $node test"
# the same worktrees reached through a link to the workspace's scratchpads, as ~/ws/scratchpads/<workspace>/ is
ln -s "$w/scratchpads" "$w/linked"
check PASS "cd $w/linked/renderer/wt-review-bridge-s1-aaaa1111 && node esbuild.mjs"
check PASS 'npm test' ws:reviewer "$w/linked/renderer/wt-review-bridge-s1-aaaa1111"
check PASS "cd $w/linked/renderer/wt-review-bridge-s2-bbbb2222 && ./scripts/check.sh --all"
check BLOCK "cd $w/linked/renderer/wt-review-bridge-s4-dddd4444 && node esbuild.mjs"
check PASS './build/test_points --gtest_brief=1'
check BLOCK './fix-it'
check BLOCK 'scripts/apply.sh'
check BLOCK 'curl https://example.org'
check BLOCK 'pytest; rm -rf /'
check BLOCK 'ls | xargs rm'
# anyone else passes
check PASS 'rm -rf build' ''
check PASS 'echo x > y' 'Explore'
check PASS 'git commit -m x' 'reviewer'
[[ $failed == 0 ]] && echo 'reviewer-bash.py: all cases pass'
exit $failed
