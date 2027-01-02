#!/bin/sh
# Exercise screenshots/capture.sh end to end with a stub browser: in-cluster hosts are browsed
# through the ingress gateway, and without an ingress address they fail at once with the
# reason (the run on master spent 60 s per view on names only the cluster resolves).
# Usage: ci/test-screenshots.sh [repo-root]
set -eu

root=$(cd "${1:-.}" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
    echo "FAIL: $*" >&2
    [ ! -f "$work/stdout" ] || sed 's/^/    /' "$work/stdout" >&2
    exit 1
}

# Stands in for Chromium: records its arguments and writes the file --screenshot names.
cat > "$work/chromium" <<'EOS'
#!/bin/sh
echo "$*" >> "$STUB_CALLS"
for arg in "$@"; do
    case $arg in --screenshot=*) printf 'png' > "${arg#--screenshot=}" ;; esac
done
EOS
chmod +x "$work/chromium"

# capture <case> [VAR=value...]: runs capture.sh on $work/<case>.tsv; sets $rc, $out and $calls.
capture() {
    case_name=$1
    shift
    out=$work/$case_name.out
    calls=$work/$case_name.calls
    : > "$calls"
    rc=0
    env CHROMIUM="$work/chromium" STUB_CALLS="$calls" "$@" \
        bash "$root/screenshots/capture.sh" "$work/$case_name.tsv" "$out" > "$work/stdout" 2>&1 || rc=$?
}

tab=$(printf '\t')

echo "--- in-cluster hosts, no ingress address: fail at once, browser never started"
printf 'talk%shttp://talk.makeict.svc.cluster.local/\nwww%shttp://www.makeict.svc/\n' "$tab" "$tab" > "$work/none.tsv"
started=$(date +%s)
capture none
[ $(($(date +%s) - started)) -lt 10 ] || fail "took as long as a browser timeout"
[ "$rc" -eq 1 ] || fail "exit $rc, expected 1 when no screenshot was taken"
[ ! -s "$calls" ] || fail "the browser was started for a host it cannot resolve"
grep -q '^screenshots: 0 ok, 4 failed$' "$work/stdout" || fail "wrong totals"
for shot in talk-mobile talk www-mobile www; do
    grep -q "^| $shot |.*failed: no ingress address.*SCREENSHOT_INGRESS_ADDR" "$out/summary.md" ||
        fail "summary does not say why $shot failed"
done
[ -z "$(find "$out" -name '*.png')" ] || fail "a screenshot exists"

echo "--- in-cluster host with the ingress from the environment"
printf '# a comment\nwiki%shttp://wiki.makeict.svc.cluster.local/index.php/Main_Page\n' "$tab" > "$work/ingress.tsv"
capture ingress SCREENSHOT_INGRESS_ADDR=172.18.0.2 SCREENSHOT_INGRESS_PORT=30080
[ "$rc" -eq 0 ] || fail "exit $rc"
grep -q '^screenshots: 2 ok, 0 failed$' "$work/stdout" || fail "wrong totals"
[ "$(wc -l < "$calls")" -eq 2 ] || fail "expected a phone and a desktop view"
[ "$(grep -c -- '--host-resolver-rules=MAP wiki.makeict.svc.cluster.local 172.18.0.2 ' "$calls")" -eq 2 ] ||
    fail "host not pinned to the ingress address"
[ "$(grep -c ' http://wiki.makeict.svc.cluster.local:30080/index.php/Main_Page$' "$calls")" -eq 2 ] ||
    fail "ingress port not in the URL"
[ -s "$out/wiki.png" ] && [ -s "$out/wiki-mobile.png" ] || fail "screenshots missing"

echo "--- in-cluster host with the address in the sites file"
printf 'talk%shttp://talk.makeict.svc.cluster.local/%s10.0.0.7\n' "$tab" "$tab" > "$work/column.tsv"
capture column
[ "$rc" -eq 0 ] || fail "exit $rc"
[ "$(grep -c -- '--host-resolver-rules=MAP talk.makeict.svc.cluster.local 10.0.0.7 ' "$calls")" -eq 2 ] ||
    fail "host not pinned to the address in column 3"

echo "--- public host needs no ingress; one reachable site is a pass"
printf 'talk%shttp://talk.makeict.svc.cluster.local/\nmakeict%shttps://makeict.org/\n' "$tab" "$tab" > "$work/mixed.tsv"
capture mixed
[ "$rc" -eq 0 ] || fail "exit $rc"
grep -q '^screenshots: 2 ok, 2 failed$' "$work/stdout" || fail "wrong totals"
[ "$(grep -c ' https://makeict.org/$' "$calls")" -eq 2 ] || fail "public site not browsed"
if grep -q -- '--host-resolver-rules' "$calls"; then fail "public host was pinned"; fi

echo "screenshots: OK"
