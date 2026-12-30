#!/bin/bash
# Pulls fresh snow numbers and publishes data.json to the website if anything changed.
# Run from an up-to-date clone:  bash build/refresh.sh
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
python3 "$repo/build/snow.py" "$work" > "$work/snow.txt" || python3 "$repo/build/snow.py" "$work" > "$work/snow.txt"
python3 - "$work/data.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert len(d["resorts"]) >= 40 and len(d["days"]) == 7, "data looks incomplete; nothing published"
print("resorts:", len(d["resorts"]), "| with a report dated today:", sum(1 for r in d["resorts"] if r.get("p0") is not None))
PY
cp "$work/data.json" "$repo/data.json"
if [ -z "$(git -C "$repo" status --porcelain data.json)" ]; then echo "no change since the last refresh"; exit 0; fi
git -C "$repo" commit -q data.json -m "Refresh snow data $(TZ=America/New_York date '+%Y-%m-%d %H:%M %Z')

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01PsbUATjFbfyuhpMX4yX2Mr"
for i in 1 2 3; do
  if git -C "$repo" push -q origin main; then echo "published to the website"; exit 0; fi
  sleep $((i * 5))
done
echo "push failed"; exit 1
