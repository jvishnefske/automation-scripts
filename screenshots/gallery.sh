#!/usr/bin/env bash
# Build a static HTML gallery from capture.sh output.
# Usage: gallery.sh <capture outdir> <site dir>
set -euo pipefail
src=$1
site=$2
mkdir -p "$site"
cp "$src"/*.png "$site"/ 2>/dev/null || true
stamp=$(date -u '+%Y-%m-%d %H:%M UTC')
run=${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}/actions/runs/${GITHUB_RUN_ID:-}
{
  printf '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">\n'
  printf '<title>Site screenshots</title>\n'
  printf '<style>body{font-family:sans-serif;margin:1rem;background:#111;color:#eee}'
  printf 'figure{margin:0 0 2rem}img{max-width:100%%;border:1px solid #444}a{color:#8cf}</style>\n'
  printf '<h1>Site screenshots</h1><p>%s &middot; <a href="%s">run</a></p>\n' "$stamp" "$run"
  for png in "$site"/*.png; do
    [ -e "$png" ] || continue
    name=$(basename "$png" .png)
    printf '<figure><figcaption><a href="%s.png">%s</a></figcaption><img src="%s.png" alt="%s" loading="lazy"></figure>\n' \
      "$name" "$name" "$name" "$name"
  done
  if [ -f "$src/summary.md" ]; then
    printf '<h2>Results</h2><pre>'
    sed 's/&/\&amp;/g; s/</\&lt;/g' "$src/summary.md"
    printf '</pre>\n'
  fi
} > "$site/index.html"
