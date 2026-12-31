#!/bin/bash
# Fetches the engine, runs all tests, and packs the Python backend into backend/dist.
set -euo pipefail
cd "$(dirname "$0")/.."

scripts/fetch_engine.sh

(cd backend && uv sync --quiet && uv run pytest -q) &
backend_tests=$!
(cd app && npm test) &
app_tests=$!
wait $backend_tests
wait $app_tests

only_here=()
if [ "$(uname -s)" = Darwin ]; then
  only_here=(--hidden-import Vision --hidden-import Foundation --hidden-import objc)
fi
# PYTHONPATH lets PyInstaller list what is in myriad.live, where the sources are found by themselves.
(cd backend && PYTHONPATH="$PWD" uv run pyinstaller --noconfirm --clean --log-level WARN \
  --name myriad-backend --onedir --console \
  --add-data "myriad/db/migrations:myriad/db/migrations" \
  --add-data "myriad/config/models.json:myriad/config" \
  --add-data "myriad/config/base_rates.json:myriad/config" \
  --add-data "myriad/config/statistics.json:myriad/config" \
  --collect-submodules uvicorn \
  --collect-all pypdfium2 --collect-all pypdfium2_raw --collect-data docx \
  --collect-submodules duckdb \
  --collect-submodules myriad.live \
  --collect-data trafilatura \
  --collect-all lightgbm \
  --add-data "myriad/export/fonts:myriad/export/fonts" \
  ${only_here[@]+"${only_here[@]}"} \
  --paths . launcher.py)

packaged=$(backend/dist/myriad-backend/myriad-backend sources)
expected=$(cd backend && uv run python -m myriad sources)
if [ -z "$expected" ] || [ "$packaged" != "$expected" ]; then
  echo "The packaged backend has the sources '$packaged', but should have '$expected'" >&2
  exit 1
fi
