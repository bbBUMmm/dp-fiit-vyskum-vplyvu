#!/usr/bin/env bash
# run.sh -- the browser tests against the application's Docker stack with a
# throw-away configuration (tests/stack.sh, http://127.0.0.1:18080): start,
# test, remove. Needs Docker, node and playwright:
#   PLAYWRIGHT_MODULE=/path/to/node_modules/playwright tests/e2e/run.sh
# (npm i playwright once, or point PLAYWRIGHT_MODULE at an existing install)
set -euo pipefail
cd "$(dirname "$0")/../.."
STACK_DIR="$(mktemp -d)"
export STACK_DIR
trap 'tests/stack.sh down >/dev/null 2>&1 || true' EXIT
export BASE="http://127.0.0.1:${STACK_PORT:-18080}" SHOTS="${SHOTS:-e2e-shots}"
tests/stack.sh up
node tests/e2e/ui.cjs
# the second script needs a stack without the first one's open lessons
tests/stack.sh down
tests/stack.sh up
export RUNS_DIR="$STACK_DIR/RUNS"        # the stack's RUNS: the test checks the files written there
node tests/e2e/ui_more.cjs
# the screen lock in real full screen, on a clean stack again
tests/stack.sh down
tests/stack.sh up
node tests/e2e/lock.cjs
