#!/usr/bin/env bash
# Build programs into build/ (static executables; no clang or libc needed): tools/build.sh [zenohd|z_put|...]...
# Without names: the router, all examples and tests/native. JOBS=<n> sets how many are built at once.
set -euo pipefail
cd "$(dirname "$0")/.."
. tools/env.sh
mkdir -p build
names=("$@")
if [ ${#names[@]} -eq 0 ]; then names=(zenohd $(ls examples/*.loup tests/native/*.loup | sed 's|.*/||; s/\.loup$//')); fi
# loup-build does not see that a package of the toolchain's own (loup.crypto) has changed, and would keep the old program: so a hash of
# what belongs to the toolchain is written into each manifest
TOOLCHAIN="$(cd "$LOUP_HOME/share/loup" && find -L . -type f | LC_ALL=C sort | tr '\n' '\0' | xargs -0 sha256sum | sha256sum | cut -c1-64)"
export TOOLCHAIN
build_one() {
    local name="$1" dir="build/packages/$1"
    # each program is a package of its own, whose modules come from source/ by LOUPPATH
    mkdir -p "$dir"
    case "$name" in
        zenohd) cp source/zenohd/main.loup "$dir/main.loup" ;;
        z_*) cp "examples/$name.loup" "$dir/main.loup" ;;
        *) cp "tests/native/$name.loup" "$dir/main.loup" ;;
    esac
    sed -e "s/^name = .*/name = \"${name//_/-}\"/" -e 's/^entry = .*/entry = "main.loup"/' loupy-zenoh.lppkg > "$dir/$name.lppkg"
    echo "# toolchain: $TOOLCHAIN" >> "$dir/$name.lppkg"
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
