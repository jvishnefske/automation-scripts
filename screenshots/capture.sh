#!/usr/bin/env bash
# Screenshot every site in sites.tsv with headless Chromium.
# Usage: capture.sh [sites.tsv] [outdir]
# Writes <outdir>/<name>.png per reachable site and <outdir>/summary.md.
# Exit 0 if at least one screenshot was taken, 1 if none were.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
sites=${1:-$here/sites.tsv}
out=${2:-screenshots-out}
width=${SCREENSHOT_WIDTH:-1440}
height=${SCREENSHOT_HEIGHT:-900}
chrome=${CHROMIUM:-$(command -v chromium || command -v chromium-browser || command -v google-chrome || true)}
[ -n "$chrome" ] || { echo "no chromium on PATH (set CHROMIUM)" >&2; exit 1; }

mkdir -p "$out"
summary=$out/summary.md
printf '| site | url | result |\n|---|---|---|\n' > "$summary"
ok=0
fail=0

while IFS=$'\t' read -r name url addr _ || [ -n "$name" ]; do
  case $name in ''|'#'*) continue ;; esac
  host=${url#*://}; host=${host%%/*}; host=${host%%:*}
  rules=()
  if [ -n "${addr:-}" ]; then rules=(--host-resolver-rules="MAP $host $addr"); fi
  png=$out/$name.png
  profile=$(mktemp -d)
  # --virtual-time-budget lets client-side apps (Grafana) render before the shot.
  if timeout 60 "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
       --user-data-dir="$profile" --window-size="$width,$height" \
       --virtual-time-budget=15000 "${rules[@]}" \
       --screenshot="$png" "$url" >"$out/$name.log" 2>&1 && [ -s "$png" ] \
     && ! grep -qE 'net::ERR_|ERR_CONNECTION|ERR_NAME' "$out/$name.log"; then
    echo "ok   $name $url"
    printf '| %s | %s | ok |\n' "$name" "$url" >> "$summary"
    ok=$((ok + 1))
  else
    rm -f "$png"
    reason=$(grep -oE 'net::ERR_[A-Z_]+' "$out/$name.log" | head -1 || true)
    echo "FAIL $name $url ${reason:-timeout or empty}"
    printf '| %s | %s | failed: %s |\n' "$name" "$url" "${reason:-timeout or empty}" >> "$summary"
    fail=$((fail + 1))
  fi
  rm -rf "$profile"
done < "$sites"

echo "screenshots: $ok ok, $fail failed"
[ "$ok" -gt 0 ]
