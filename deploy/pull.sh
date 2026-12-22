#!/bin/sh
# Gitless deploy for automation-scripts: pull the signed deploy bundle and image from GHCR, verify
# both with cosign against the publish workflow's keyless identity, then install the
# Podman quadlets and restart what changed.  Hosts never clone the git repository.
#
# Settings can be overridden from the environment (see automation-scripts-pull.service).
set -eu

REPO="${REPO:-automation-scripts}"
OWNER="${OWNER:-jvishnefske}"
IMAGE="${IMAGE:-ghcr.io/jvishnefske/automation-scripts}"
ARTIFACT="${ARTIFACT:-${IMAGE}-deploy}"
TAG="${TAG:-main}"
# Branch whose publish workflow signs releases (the repository's default branch).
BRANCH="${BRANCH:-master}"
QUADLET_DIR="${QUADLET_DIR:-/etc/containers/systemd}"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
BIN_DIR="${BIN_DIR:-/usr/local/libexec/makeict}"
STATE_DIR="${STATE_DIR:-/var/lib/makeict-deploy/${REPO}}"
# 1: run the image by the digest that was just verified (works with any Podman).
# 0: keep Image=...:main + AutoUpdate=registry and let podman-auto-update.timer pull,
#    relying on /etc/containers/policy.json for signature checks.
PIN_DIGESTS="${PIN_DIGESTS:-1}"
ISSUER="https://token.actions.githubusercontent.com"
IDENTITY="https://github.com/${OWNER}/${REPO}/.github/workflows/publish.yml@refs/heads/${BRANCH}"

log() {
    printf '%s: %s\n' "${REPO}-pull" "$*" >&2
}

verify() {
    artifact_ref=$1
    cosign verify --certificate-oidc-issuer "$ISSUER" --certificate-identity "$IDENTITY" "$artifact_ref" >/dev/null
}

for tool in cosign oras podman systemctl; do
    command -v "$tool" >/dev/null 2>&1 || { log "missing required tool: $tool"; exit 1; }
done

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT INT TERM

deploy_digest="$(oras resolve "${ARTIFACT}:${TAG}")"
image_digest="$(oras resolve "${IMAGE}:${TAG}")"
verify "${ARTIFACT}@${deploy_digest}"
verify "${IMAGE}@${image_digest}"

mkdir -p "$STATE_DIR"
current="${deploy_digest} ${image_digest} pin=${PIN_DIGESTS}"
if [ -f "$STATE_DIR/installed" ] && [ "$(cat "$STATE_DIR/installed")" = "$current" ]; then
    log "already at ${deploy_digest} / ${image_digest}"
    exit 0
fi

oras pull --output "$work" "${ARTIFACT}@${deploy_digest}" >/dev/null
bundle="$work/deploy"
if [ ! -d "$bundle" ]; then
    log "artifact ${ARTIFACT}@${deploy_digest} has no deploy/ directory"
    exit 1
fi

# Pre-fetch the verified image so the restart below does not race the registry.
podman pull --quiet "${IMAGE}@${image_digest}" >/dev/null

mkdir -p "$QUADLET_DIR" "$UNIT_DIR" "$BIN_DIR"
set --
changed=0
for src in "$bundle"/*.container "$bundle"/*.network "$bundle"/*.volume; do
    [ -f "$src" ] || continue
    name="$(basename "$src")"
    staged="$work/staged-$name"
    if [ "$PIN_DIGESTS" = "1" ]; then
        sed -e "s|^Image=${IMAGE}:${TAG}\$|Image=${IMAGE}@${image_digest}|" \
            -e "\\|^Image=${IMAGE}@|,\$ { /^AutoUpdate=registry\$/d; }" "$src" > "$staged"
    else
        cp "$src" "$staged"
    fi
    if ! cmp -s "$staged" "$QUADLET_DIR/$name"; then
        install -m 0644 "$staged" "$QUADLET_DIR/$name"
        changed=1
    fi
    unit="${name%.container}"
    # Timer-driven (oneshot) services run on their schedule, not on every deploy.
    if [ "$unit" != "$name" ] && [ ! -f "$bundle/$unit.timer" ]; then
        set -- "$@" "$unit.service"
    fi
done

for src in "$bundle"/*.service "$bundle"/*.timer; do
    [ -f "$src" ] || continue
    name="$(basename "$src")"
    if ! cmp -s "$src" "$UNIT_DIR/$name"; then
        install -m 0644 "$src" "$UNIT_DIR/$name"
        changed=1
    fi
done

if ! cmp -s "$bundle/pull.sh" "$BIN_DIR/${REPO}-pull.sh"; then
    install -m 0755 "$bundle/pull.sh" "$BIN_DIR/${REPO}-pull.sh"
fi

if [ "$changed" = "1" ]; then
    systemctl daemon-reload
    if [ "$#" -gt 0 ]; then
        # One call so systemd orders the units (migrations before the web service, etc.).
        systemctl restart "$@"
    fi
fi

printf '%s\n' "$current" > "$STATE_DIR/installed"
log "installed ${ARTIFACT}@${deploy_digest} with ${IMAGE}@${image_digest}"
