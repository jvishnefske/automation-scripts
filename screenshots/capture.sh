#!/usr/bin/env bash
# Screenshot every site in sites.tsv with headless Chromium.
# Usage: capture.sh [sites.tsv] [outdir]
# Writes <outdir>/<name>-mobile.png (390px phone view) and <name>.png (desktop) per site and <outdir>/summary.md.
# Exit 0 if at least one screenshot was taken, 1 if none were.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
sites=${1:-$here/sites.tsv}
out=${2:-screenshots-out}
width=${SCREENSHOT_WIDTH:-1440}
height=${SCREENSHOT_HEIGHT:-900}
mobile_width=${SCREENSHOT_MOBILE_WIDTH:-390}
mobile_height=${SCREENSHOT_MOBILE_HEIGHT:-844}
mobile_ua='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'
chrome=${CHROMIUM:-$(command -v chromium || command -v chromium-browser || command -v google-chrome || true)}
[ -n "$chrome" ] || { echo "no chromium on PATH (set CHROMIUM)" >&2; exit 1; }

mkdir -p "$out"
summary=$out/summary.md
printf '| shot | view | url | result |\n|---|---|---|---|\n' > "$summary"
ok=0
fail=0

# shoot <name> <url> <label> <width> <height> [extra chromium args...]
shoot() {
  local name=$1 url=$2 label=$3 w=$4 h=$5
  shift 5
  local png=$out/$name.png profile reason
  profile=$(mktemp -d)
  # --virtual-time-budget lets client-side apps (Grafana) render before the shot.
  if timeout 60 "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
       --user-data-dir="$profile" --window-size="$w,$h" \
       --virtual-time-budget=15000 "$@" \
       --screenshot="$png" "$url" >"$out/$name.log" 2>&1 && [ -s "$png" ] \
     && ! grep -qE 'net::ERR_|ERR_CONNECTION|ERR_NAME' "$out/$name.log"; then
    echo "ok   $name $url"
    printf '| %s | %s | %s | ok |\n' "$name" "$label" "$url" >> "$summary"
    ok=$((ok + 1))
  else
    rm -f "$png"
    reason=$(grep -oE 'net::ERR_[A-Z_]+' "$out/$name.log" | head -1 || true)
    echo "FAIL $name $url ${reason:-timeout or empty}"
    printf '| %s | %s | %s | failed: %s |\n' "$name" "$label" "$url" "${reason:-timeout or empty}" >> "$summary"
    fail=$((fail + 1))
  fi
  rm -rf "$profile"
}

while IFS=$'\t' read -r name url addr _ || [ -n "$name" ]; do
  case $name in ''|'#'*) continue ;; esac
  host=${url#*://}; host=${host%%/*}; host=${host%%:*}
  addr=${addr:-${SCREENSHOT_INGRESS_ADDR:-}}
  if [ -n "${SCREENSHOT_INGRESS_PORT:-}" ] && [[ "$url" =~ ^(https?://[^/:]+)(/.*)?$ ]]; then
    url="${BASH_REMATCH[1]}:${SCREENSHOT_INGRESS_PORT}${BASH_REMATCH[2]}"
  fi
  rules=()
  if [ -n "${addr:-}" ]; then rules=(--host-resolver-rules="MAP $host $addr"); fi
  # Phone view (what the site serves to a phone) and desktop view.
  shoot "$name-mobile" "$url" mobile "$mobile_width" "$mobile_height" \
    --force-device-scale-factor=2 --user-agent="$mobile_ua" "${rules[@]}"
  shoot "$name" "$url" desktop "$width" "$height" "${rules[@]}"
done < "$sites"

echo "screenshots: $ok ok, $fail failed"
[ "$ok" -gt 0 ]