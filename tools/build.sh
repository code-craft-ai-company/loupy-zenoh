#!/usr/bin/env bash
# Build programs into build/ (static executables; no clang or libc needed): tools/build.sh [zenohd|z_put|...]...
# Without names: the router and all examples. JOBS=<n> sets how many are built at once.
set -euo pipefail
cd "$(dirname "$0")/.."
. tools/env.sh
mkdir -p build
names=("$@")
if [ ${#names[@]} -eq 0 ]; then names=(zenohd $(cd examples && ls *.loup | sed 's/\.loup$//')); fi
build_one() {
    local name="$1" dir="build/packages/$1"
    # each program is a package of its own, whose modules come from source/ by LOUPPATH
    mkdir -p "$dir"
    if [ "$name" = zenohd ]; then cp source/zenohd/main.loup "$dir/main.loup"; else cp "examples/$name.loup" "$dir/main.loup"; fi
    sed -e "s/^name = .*/name = \"${name//_/-}\"/" -e 's/^entry = .*/entry = "main.loup"/' loupy-zenoh.lppkg > "$dir/$name.lppkg"
    if loup-build "$dir" --runtime libos -o "build/$name" > "$dir/build.log" 2>&1; then
        echo "built build/$name"
    else
        grep -v 'W_ANY_IN_AOT_MODE' "$dir/build.log" >&2
        echo "failed: $name" >&2
        return 1
    fi
}
export -f build_one
printf '%s\n' "${names[@]}" | xargs -P "${JOBS:-3}" -I{} bash -c 'build_one {}'
