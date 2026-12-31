#!/bin/bash
# Builds Myriad.app and a disk image to install it from. Neither is signed by Apple.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$PATH"

scripts/build_backend.sh

# With CI set, the disk image is made without opening Finder, so it also works with a locked screen.
(cd app && CI=true npx tauri build --bundles app,dmg)
echo "Built: app/src-tauri/target/release/bundle/macos/Myriad.app"
echo "Built: $(ls app/src-tauri/target/release/bundle/dmg/*.dmg)"
