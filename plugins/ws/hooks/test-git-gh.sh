#!/usr/bin/env bash
# Feeds sample commands to git-gh.py and checks its decision: ALLOW, BLOCK or - (left to Claude Code's rules).
hook=$(dirname "$0")/git-gh.py
failed=0
check() {
  local expected=$1 command=$2 out rc got
  out=$(jq -n --arg c "$command" '{tool_input: {command: $c}}' | "$hook" 2>/dev/null)
  rc=$?
  got=$([[ $rc == 2 ]] && echo BLOCK || { [[ -n $out ]] && echo ALLOW || echo -; })
  [[ $got == "$expected" ]] || { echo "FAIL: expected $expected, got $got: $command"; failed=1; }
}
check ALLOW 'git -C src/a status --short'
check ALLOW 'git -C /home/x/src/a log --oneline -3 | head -5'
check ALLOW 'git -C src/a branch -vv && echo "---" && git -C src/a log -1'
check ALLOW 'git -C src/a remote -v'
check ALLOW 'git -C src/a fetch autobuild'
check ALLOW 'git -C "src/my pkg" status'
check -     'git -C src/a -c core.fsmonitor=evil status'
check -     'git -C src/a log --output=/tmp/x'
check -     'git -C src/a branch -D main'
check -     'git -C src/a remote add x y'
check -     'git -C src/a status; rm -rf /'
check -     'git -C src/a status > out.txt'
check -     'git -C src/a log $(evil)'
check -     'git status'
check -     'git -C src/a commit -m x'
check -     'echo hi'
check -     'cd /ws && grep "git -C" notes.md'
check -     "python3 - <<'EOF'
text = '''
cd ~/ws/robots/robots-ue
git clone -b main repo
'''
EOF"
check -     $'cat > notes.md <<EOF\ncd src/a\ngit status\nEOF'
check BLOCK $'cat <<EOF\nhello\nEOF\ncd src/a && git status'
check BLOCK 'cd src/a && git status'
check BLOCK 'cd a 2>/dev/null || cd b; git status'
check BLOCK 'gh -R org/repo pr list --limit 1'
check BLOCK 'gh --repo org/repo issue view 3'
check -     'gh pr list -R org/repo'
[[ $failed == 0 ]] && echo 'git-gh.py: all cases pass'
exit $failed
