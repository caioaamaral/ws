#!/usr/bin/env bash
# Feeds sample commands to reviewer-bash.py as the reviewer subagent and checks its decision: PASS or BLOCK; and that
# every other session and subagent passes whatever it runs.
hook=$(dirname "$0")/reviewer-bash.py
failed=0
check() {  # check <expected> <command> [<agent_type>]
  local expected=$1 command=$2 agent=${3-ws:reviewer} rc got
  jq -n --arg c "$command" --arg a "$agent" '{tool_input: {command: $c}} + (if $a == "" then {} else {agent_type: $a} end)' |
    "$hook" 2>/dev/null
  rc=$?
  got=$([[ $rc == 2 ]] && echo BLOCK || echo PASS)
  [[ $got == "$expected" ]] || { echo "FAIL: expected $expected, got $got: $command (${agent:-main})"; failed=1; }
}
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
