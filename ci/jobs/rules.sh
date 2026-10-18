#!/usr/bin/env bash
# kind: autoproj
# scope: workspace
# .claude/rules: every src/ glob of a rule's `paths:` matches at least one file (a renamed package leaves a rule that
# never loads; other globs, such as issues/ or repports/ folders not made yet, are only noted), and each rule stays
# under the ~150 lines it is allowed (it is loaded whole).
set -uo pipefail
python3 - "$WS_ROOT" <<'EOF'
import glob, os, re, sys
root = sys.argv[1]
status = 0
for rule in sorted(glob.glob(os.path.join(root, '.claude/rules/*.md'))):
    text = open(rule).read()
    name = os.path.relpath(rule, root)
    front = re.match(r'---\n(.*?)\n---\n', text, re.S)
    paths = re.findall(r'^\s*-\s*["\']?([^"\'\n]+)', front.group(1), re.M) if front else []
    for pattern in paths:
        if glob.glob(os.path.join(root, pattern), recursive=True):
            continue
        if pattern.startswith('src/'):
            print(f'   {name}: paths: {pattern} matches nothing (renamed or removed package?)')
            status = 1
        else:
            print(f'   note: {name}: paths: {pattern} matches nothing yet')
    lines = text.count('\n')
    if lines > 150:
        print(f'   {name}: {lines} lines (limit ~150)')
        status = 1
print(f"   {len(glob.glob(os.path.join(root, '.claude/rules/*.md')))} rules checked")
sys.exit(status)
EOF
