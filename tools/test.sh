#!/usr/bin/env bash
# The unit tests, one process a file, side by side: tools/test.sh [file]...
set -uo pipefail
cd "$(dirname "$0")/.."
. tools/env.sh
[ $# -eq 0 ] && set -- tests/unit/*_test.lpscr
one() { if out="$(loup-bootstrap test --no-parallel --file "$1" 2>&1)"; then echo "ok   $1: $(tail -1 <<<"$out")"; else echo "$out"; echo "FAIL $1"; return 1; fi; }
export -f one
printf '%s\n' "$@" | xargs -P "${JOBS:-4}" -I{} bash -c 'one {}'
