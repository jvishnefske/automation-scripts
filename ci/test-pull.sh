#!/bin/sh
# Exercise deploy/pull.sh end to end with stub cosign/oras/podman/systemctl.
# Usage: ci/test-pull.sh <repo-dir> <REPO> <image> [branch]
set -eu
repo_dir="$1"; REPO="$2"; IMG="$3"; BRANCH="${4:-master}"
t="$(mktemp -d)"; mkdir -p "$t/bin" "$t/root"
cat > "$t/bin/oras" <<EOS
#!/bin/sh
case "\$1" in
  resolve) case "\$2" in *-deploy:*) echo sha256:dddd;; *) echo sha256:iiii;; esac ;;
  pull) out="\$3"; mkdir -p "\$out"; cp -r "$repo_dir/deploy" "\$out/deploy" ;;
esac
EOS
cat > "$t/bin/cosign" <<EOS
#!/bin/sh
echo "\$@" >> "$t/cosign.log"
case "\$*" in *"--certificate-identity https://github.com/jvishnefske/$REPO/.github/workflows/publish.yml@refs/heads/$BRANCH"*) exit 0;; esac
exit 1
EOS
printf '#!/bin/sh\necho "$@" >> "%s/podman.log"\n' "$t" > "$t/bin/podman"
printf '#!/bin/sh\necho "$@" >> "%s/systemctl.log"\n' "$t" > "$t/bin/systemctl"
chmod +x "$t/bin/"*
run() { PATH="$t/bin:$PATH" QUADLET_DIR="$t/root/quadlets" UNIT_DIR="$t/root/units" BIN_DIR="$t/root/bin" STATE_DIR="$t/root/state" sh "$repo_dir/deploy/pull.sh"; }
run
echo "--- installed quadlets:"; ls "$t/root/quadlets" "$t/root/units"
grep -H '^Image=\|^AutoUpdate=' "$t/root/quadlets/"*.container
grep -q "^Image=${IMG}@sha256:iiii\$" "$t/root/quadlets/${REPO}.container" || { echo "FAIL: image not pinned"; exit 1; }
if sed -n "\\|^Image=${IMG}@|,\$p" "$t/root/quadlets/${REPO}.container" | grep -q '^AutoUpdate='; then
    echo "FAIL: AutoUpdate left on a pinned image"; exit 1
fi
echo "--- systemctl:"; cat "$t/systemctl.log"
echo "--- second run (no change expected):"; run
wc -l < "$t/systemctl.log"
echo "--- wrong identity must fail:"
sed -i "s#refs/heads/$BRANCH\"\*) exit 0#refs/heads/other\"*) exit 0#" "$t/bin/cosign"; rm -f "$t/root/state/installed"
if run 2>/dev/null; then echo "FAIL: accepted bad identity"; exit 1; else echo "rejected as expected"; fi
rm -rf "$t"
