#!/bin/bash
# Downloads the pinned llama.cpp build, verifies it, and keeps only what Myriad uses.
set -euo pipefail
cd "$(dirname "$0")/.."

BUILD=b13815
SHA256=85c001c5f5dd957c597183fc436972e905a36fdd80bf6c7cf28655ac91af54c0
ARCHIVE="llama-$BUILD-bin-macos-arm64.tar.gz"
TARGET=vendor/engine

[ "$(cat "$TARGET/VERSION" 2>/dev/null)" = "$BUILD" ] && exit 0

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -sSfL -o "$work/$ARCHIVE" \
  "https://github.com/ggml-org/llama.cpp/releases/download/$BUILD/$ARCHIVE"
echo "$SHA256  $work/$ARCHIVE" | shasum -a 256 -c -
tar -xzf "$work/$ARCHIVE" -C "$work"
source="$work/llama-$BUILD"

rm -rf "$TARGET"
mkdir -p "$TARGET"
cp "$source/LICENSE" "$TARGET/"
# Copy each program with the libraries it links to. cp follows the version symlinks.
pending=(llama-server llama-fit-params)
while [ ${#pending[@]} -gt 0 ]; do
  name=${pending[0]}
  pending=("${pending[@]:1}")
  [ -e "$TARGET/$name" ] && continue
  cp -L "$source/$name" "$TARGET/$name"
  while read -r library; do
    pending+=("$library")
  done < <(otool -L "$source/$name" | sed -n 's|^[[:space:]]*@rpath/\([^ ]*\).*|\1|p')
done
"$TARGET/llama-server" --version
echo "$BUILD" > "$TARGET/VERSION"
