#!/usr/bin/env bash
# The package's integration specs (tests/integration): the ported commands end to end through ws.cli.main, on a
# made-up instance, against the outputs recorded before the port; the config parser against git itself.
set -uo pipefail
. "$CI_DIR/lib/specs.sh"
specs tests/integration
