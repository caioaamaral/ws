#!/usr/bin/env bash
# The package's unit specs (tests/unit): each module's functions in process, on tmp_path folders, no subprocess but
# git: config files, workspaces and their search, roles and templates, the console, the CLI's options.
set -uo pipefail
. "$CI_DIR/lib/specs.sh"
specs tests/unit
