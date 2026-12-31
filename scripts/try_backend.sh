#!/bin/bash
# Starts the packed backend the way the app does, asks if it is well, and makes a PDF with it.
# Usage: try_backend.sh <folder with backend/ and engine/>
set -euo pipefail
resources=$1
work=$(mktemp -d)
trap 'exec 3>&-; wait || true; rm -rf "$work"' EXIT

"$resources/engine/llama-server" --version
mkfifo "$work/in"
"$resources/backend/myriad-backend" --data-dir "$work/data" --engine-dir "$resources/engine" \
  < "$work/in" > "$work/out" 2> "$work/log" &
exec 3> "$work/in"
token=$(printf 'x%.0s' {1..64})
echo "$token" >&3
for _ in $(seq 60); do
  [ -s "$work/out" ] && break
  sleep 0.5
done
port=$(sed -n 's/.*"port": \([0-9]*\).*/\1/p' "$work/out")
[ -n "$port" ] || { cat "$work/out" "$work/log" >&2; exit 1; }
ask() { curl -sS --fail-with-body --noproxy 127.0.0.1 -H "Authorization: Bearer $token" "$@"; echo; }
ask "http://127.0.0.1:$port/health"
ask "http://127.0.0.1:$port/hardware"
ask -H "Content-Type: application/json" "http://127.0.0.1:$port/export" -d "{
  \"path\": \"$work/plan.pdf\", \"kind\": \"pdf\",
  \"document\": {\"title\": \"Test\", \"footer\": \"\", \"blocks\": [{\"kind\": \"text\", \"text\": \"Hej\"}]}}"
[ "$(head -c 5 "$work/plan.pdf")" = "%PDF-" ]
echo "The packed backend works."
