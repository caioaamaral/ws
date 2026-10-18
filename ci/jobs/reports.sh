#!/usr/bin/env bash
# The reports' scripts parse (bash -n, py_compile): the reports in ~/ws/repports if any, and
# the workspace's repports/. Running them can cost money or need a build: do it by hand when a report's subject
# changed.
set -uo pipefail
status=0
count=0
for dir in "$WS_HOME/repports" ${WS_ROOT:+"$WS_ROOT/repports"}; do
  [[ -d $dir ]] || { [[ $dir == "$WS_HOME/repports" ]] && continue; echo "   missing $dir"; status=1; continue; }
  while IFS= read -r script; do
    count=$((count + 1))
    case $script in
      *.sh) bash -n "$script" || { echo "   $script does not parse"; status=1; } ;;
      *.py) python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$script" ||
              { echo "   $script does not compile"; status=1; } ;;
    esac
  done < <(find "$dir" \( -name out -o -name node_modules -o -name build -o -name .git \) -prune -o \
    -type f \( -name '*.sh' -o -name '*.py' \) -print)
done
echo "   $count scripts parse"
exit $status
