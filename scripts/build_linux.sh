#!/bin/bash
# Builds a package for Debian, Ubuntu and similar systems, 64-bit Intel or AMD.
# Needs: libwebkit2gtk-4.1-dev librsvg2-dev patchelf file binutils
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$PATH"

scripts/build_backend.sh

(cd app && npx tauri build --bundles deb)
echo "Built: $(ls app/src-tauri/target/release/bundle/deb/*.deb)"
