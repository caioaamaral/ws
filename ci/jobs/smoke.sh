#!/usr/bin/env bash
# Smoke (tests/smoke): a few read-only commands of the checkout under test on this machine's own ~/ws: ws ls, each
# workspace's root, ws claude list --json, and ws claude peers --hook within its time budget. Skipped without ~/ws.
set -uo pipefail
. "$CI_DIR/lib/specs.sh"
specs tests/smoke
