#!/usr/bin/env bash
# Build a phone-friendly HTML gallery from capture.sh output.
# Usage: gallery.sh <capture outdir> <site dir>
# One card per site: the phone screenshot inline (fits a phone screen),
# the desktop screenshot one tap away. Tap any image for full size.
set -euo pipefail
src=$1
site=$2
mkdir -p "$site"
cp "$src"/*.png "$site"/ 2>/dev/null || true
stamp=$(date -u '+%Y-%m-%d %H:%M UTC')
run=${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}/actions/runs/${GITHUB_RUN_ID:-}

# Site names (from either screenshot of each site), deduplicated.
names=$(for f in "$site"/*.png; do [ -e "$f" ] && basename "$f" .png || true; done | sed 's/-mobile$//' | awk '!seen[$0]++')

{
  cat <<'HEAD'
<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Site screenshots</title>
<style>
*{box-sizing:border-box}
body{overflow-x:hidden;font-family:system-ui,sans-serif;margin:0;background:#111;color:#eee}
header{position:sticky;top:0;background:#111e;padding:.6rem 1rem;border-bottom:1px solid #333}
header h1{font-size:1.1rem;margin:0}header p{margin:.2rem 0 0;font-size:.85rem;color:#aaa}
nav{display:flex;gap:.4rem;overflow-x:auto;padding:.5rem 1rem}
nav a{flex:none;padding:.35rem .7rem;border-radius:1rem;background:#2a2a2a;color:#eee;text-decoration:none;font-size:.9rem}
section{padding:0 1rem 1.5rem;border-bottom:1px solid #222}
h2{font-size:1rem;margin:1rem 0 .5rem}
img{display:block;width:100%;max-width:420px;height:auto;border:1px solid #444;border-radius:6px}
details{margin-top:.6rem}summary{padding:.5rem 0;color:#8cf;font-size:.95rem}
details img{max-width:100%}
a{color:#8cf}.missing{color:#f88;font-size:.9rem}
pre{white-space:pre-wrap;font-size:.8rem;padding:0 1rem}
</style>
HEAD
  printf '<header><h1>Site screenshots</h1><p>%s &middot; <a href="%s">workflow run</a></p></header>\n' "$stamp" "$run"
  printf '<nav>'
  for n in $names; do printf '<a href="#%s">%s</a>' "$n" "$n"; done
  printf '</nav>\n'
  for n in $names; do
    printf '<section id="%s"><h2>%s</h2>\n' "$n" "$n"
    if [ -e "$site/$n-mobile.png" ]; then
      printf '<a href="%s-mobile.png"><img src="%s-mobile.png" alt="%s on a phone"></a>\n' "$n" "$n" "$n"
    else
      printf '<p class="missing">phone view failed</p>\n'
    fi
    if [ -e "$site/$n.png" ]; then
      printf '<details><summary>Desktop view</summary><a href="%s.png"><img src="%s.png" alt="%s on desktop" loading="lazy"></a></details>\n' "$n" "$n" "$n"
    else
      printf '<p class="missing">desktop view failed</p>\n'
    fi
    printf '</section>\n'
  done
  if [ -f "$src/summary.md" ]; then
    printf '<h2 style="padding:0 1rem">Results</h2><pre>'
    sed 's/&/\&amp;/g; s/</\&lt;/g' "$src/summary.md"
    printf '</pre>\n'
  fi
} > "$site/index.html"
