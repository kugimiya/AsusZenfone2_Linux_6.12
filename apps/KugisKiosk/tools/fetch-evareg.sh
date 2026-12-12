#!/usr/bin/env bash
# Download all in-scope EVA-UI registry specs into web/registry/.
# Sync Block is intentionally NOT fetched (out of scope, see docs/EVA-UI-COMPONENTS-PLAN.md).
# Usage: apps/KugisKiosk/tools/fetch-evareg.sh
set -uo pipefail
cd "$(dirname "$0")/.."            # -> apps/KugisKiosk
OUT=web/registry
mkdir -p "$OUT"
BASE="https://www.ff.bio/r"

# 42 in-scope components (Display 7 / Telemetry 17 / Overlay 8 / Inputs 9 / Nav 1)
SLUGS=(
  # Display
  accordion alert badge card collapsible stat-tile status-plate
  # Telemetry
  area-chart bar-chart line-chart hex-field connectors countdown flow
  waveform progress meter level-bars phase-plot scope offset-strips
  system-map table topo-map
  # Overlay
  alert-dialog alert-flash dialog emergency-hex emergency popover toast tooltip
  # Inputs
  button checkbox input radio segmented-control select slider switch toggle-group
  # Navigation
  tabs
)

ok=0; fail=0; failed_slugs=()
for slug in "${SLUGS[@]}"; do
  url="$BASE/eva-${slug}.json"
  dest="$OUT/eva-${slug}.json"
  body=$(curl -sS --max-time 30 -w "\n%{http_code}" "$url" 2>/dev/null)
  code=$(echo "$body" | tail -1)
  json=$(echo "$body" | head -n -1)
  if [ "$code" = "200" ] && echo "$json" | python3 -c "import json,sys;json.load(sys.stdin)" 2>/dev/null; then
    printf '%s\n' "$json" > "$dest"
    name=$(echo "$json" | python3 -c "import json,sys;print(json.load(sys.stdin).get('name','?'))" 2>/dev/null)
    printf "OK   %-20s -> %s\n" "$slug" "$name"
    ok=$((ok+1))
  else
    printf "FAIL %-20s http=%s\n" "$slug" "$code"
    rm -f "$dest"
    fail=$((fail+1)); failed_slugs+=("$slug")
  fi
done
echo "----------------------------------------"
echo "downloaded: $ok / ${#SLUGS[@]}   failed: $fail"
if [ "$fail" -gt 0 ]; then printf "failed slugs: %s\n" "${failed_slugs[*]}"; exit 1; fi