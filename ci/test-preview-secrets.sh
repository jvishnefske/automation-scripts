#!/bin/sh
# Checks flux/makeict-preview/gen-preview-secrets.sh and that the preview bundle renders with
# its output: the Secrets carry the keys CloudNativePG would write, every run gets new
# passwords, and no credentials file is tracked by git.
# Usage: ci/test-preview-secrets.sh [repo-root]
set -eu

root=$(cd "${1:-.}" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

mkdir "$work/a" "$work/b"
sh "$root/flux/makeict-preview/gen-preview-secrets.sh" "$work/a"
sh "$root/flux/makeict-preview/gen-preview-secrets.sh" "$work/b"

for name in talk-pg-app wiki-pg-app; do
    for key in username password host port dbname; do
        grep -q "^$key=." "$work/a/$name.env" || fail "$name.env has no $key"
    done
    grep -q "^host=${name%-app}-rw\$" "$work/a/$name.env" || fail "$name.env: host is not the -rw service"
done
for file in talk-pg-app.env wiki-pg-app.env preview-pg-superuser.env; do
    grep -Eq '^password=[0-9a-f]{48}$' "$work/a/$file" || fail "$file: password is not 24 random bytes in hex"
    [ "$(stat -c %a "$work/a/$file")" = 600 ] || fail "$file is readable by others"
    if [ "$(grep '^password=' "$work/a/$file")" = "$(grep '^password=' "$work/b/$file")" ]; then
        fail "$file: two runs produced the same password"
    fi
done
[ "$(sort "$work"/a/*.env | grep -c '^password=')" = "$(sort -u "$work"/a/*.env | grep -c '^password=')" ] ||
    fail "two Secrets share a password"

cp -R "$root/flux" "$work/flux"
sh "$work/flux/makeict-preview/gen-preview-secrets.sh"
kubectl kustomize "$work/flux/makeict-preview" > "$work/rendered.yaml"
for name in talk-pg-app wiki-pg-app preview-pg-superuser; do
    grep -q "^  name: $name\$" "$work/rendered.yaml" || fail "rendered bundle has no Secret $name"
done

if git -C "$root" rev-parse --git-dir > /dev/null 2>&1; then
    tracked=$(git -C "$root" ls-files 'flux/makeict-preview/*.env')
    [ -z "$tracked" ] || fail "credentials file tracked by git: $tracked"
    ignored=$(git -C "$root" check-ignore flux/makeict-preview/talk-pg-app.env || true)
    [ -n "$ignored" ] || fail "flux/makeict-preview/*.env is not in .gitignore"
fi
echo "preview secrets: OK"
