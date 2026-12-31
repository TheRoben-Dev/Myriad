#!/bin/bash
# Downloads the pinned llama.cpp build, verifies it, and keeps only what Myriad uses.
set -euo pipefail
cd "$(dirname "$0")/.."

BUILD=b13815
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)
    KIND=macos-arm64
    SHA256=85c001c5f5dd957c597183fc436972e905a36fdd80bf6c7cf28655ac91af54c0 ;;
  Linux-x86_64)
    # Vulkan runs on graphics cards from every maker. Without one, the processor is used.
    KIND=ubuntu-vulkan-x64
    SHA256=715a5c621501890590ccc23770e27d3538c2d058800d3d6482eb9d7d74c041a4 ;;
  *) echo "Myriad has no engine for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
ARCHIVE="llama-$BUILD-bin-$KIND.tar.gz"
TARGET=vendor/engine

[ "$(cat "$TARGET/VERSION" 2>/dev/null)" = "$BUILD $KIND" ] && exit 0

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -sSfL -o "$work/$ARCHIVE" \
  "https://github.com/ggml-org/llama.cpp/releases/download/$BUILD/$ARCHIVE"
if command -v sha256sum >/dev/null; then sum=sha256sum; else sum="shasum -a 256"; fi
echo "$SHA256  $work/$ARCHIVE" | $sum -c -
tar -xzf "$work/$ARCHIVE" -C "$work"
source="$work/llama-$BUILD"

rm -rf "$TARGET"
mkdir -p "$TARGET"
cp "$source/LICENSE" "$TARGET/"
# Copy each program with the libraries it links to. cp follows the version symlinks.
pending=(llama-server llama-fit-params)
libraries() {
  if [ "$(uname -s)" = Darwin ]; then
    otool -L "$1" | sed -n 's|^[[:space:]]*@rpath/\([^ ]*\).*|\1|p'
  else
    # Only the ones in the archive. The others belong to the system.
    readelf -d "$1" | sed -n 's|.*(NEEDED).*\[\(.*\)\]|\1|p' | while read -r name; do
      [ ! -e "$source/$name" ] || echo "$name"
    done
  fi
}
if [ "$(uname -s)" = Linux ]; then
  # The engine looks for these when it starts, and picks the ones that fit the computer.
  for library in "$source"/libggml-cpu-*.so "$source"/libggml-vulkan.so; do
    pending+=("$(basename "$library")")
  done
fi
while [ ${#pending[@]} -gt 0 ]; do
  name=${pending[0]}
  pending=("${pending[@]:1}")
  [ -e "$TARGET/$name" ] && continue
  cp -L "$source/$name" "$TARGET/$name"
  while read -r library; do
    pending+=("$library")
  done < <(libraries "$source/$name")
done
"$TARGET/llama-server" --version
echo "$BUILD $KIND" > "$TARGET/VERSION"
