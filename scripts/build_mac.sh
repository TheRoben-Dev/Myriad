#!/bin/bash
# Builds Myriad.app: tests, Python backend, then the desktop app around it.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$PATH"

scripts/fetch_engine.sh

(cd backend && uv sync --quiet && uv run pytest -q) &
backend_tests=$!
(cd app && npm test) &
app_tests=$!
wait $backend_tests
wait $app_tests

(cd backend && uv run pyinstaller --noconfirm --clean --log-level WARN \
  --name myriad-backend --onedir --console \
  --add-data "myriad/db/migrations:myriad/db/migrations" \
  --add-data "myriad/config/models.json:myriad/config" \
  --collect-submodules uvicorn \
  --collect-all pypdfium2 --collect-all pypdfium2_raw --collect-data docx \
  --collect-submodules duckdb \
  --collect-submodules myriad.live \
  --collect-data trafilatura --collect-data justext \
  --hidden-import Vision --hidden-import Foundation --hidden-import objc \
  launcher.py)

(cd app && npx tauri build --bundles app)
echo "Built: app/src-tauri/target/release/bundle/macos/Myriad.app"
