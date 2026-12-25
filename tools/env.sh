# Source this file: `. tools/env.sh`
# Puts the Loup toolchain on PATH and lets modules import each other by their path under source/.
LOUP_HOME="${LOUP_HOME:-$HOME/.loup}"
export PATH="$LOUP_HOME/bin:$PATH"
export LOUPPATH="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)/source${LOUPPATH:+:${LOUPPATH}}"
# loup-llbe's join threading (Loup 1.36) can lose a value that is assigned under an `and` guard.
export LOUP_LLBE_NO_JOIN_THREAD=1
