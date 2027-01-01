#!/bin/sh
# Run tests_integration against the Dapr sidecar with the image, command and component that
# deploy/ uses, then check that the state is still there after the sidecar restarts.
set -eu
engine="$(command -v podman || command -v docker)"
name=automation-state-test
api=http://127.0.0.1:3500/v1.0
state="$(mktemp -d)"

setting() { sed -n "s/^$1=//p" deploy/automation-scripts-dapr.container; }
wait_healthy() { curl -fsS --retry 30 --retry-delay 1 --retry-all-errors "$api/healthz/outbound"; }

trap '"$engine" rm --force "$name" >/dev/null; rm -rf "$state"' EXIT
setting Exec | xargs "$engine" run --detach --name "$name" --network host --read-only --cap-drop ALL \
    --user "$(id -u)" --volume "$state:/var/lib/automation-scripts" \
    --volume "$PWD/deploy/statestore.yaml:/components/statestore.yaml:ro" "$(setting Image)"
wait_healthy
pytest tests_integration
"$engine" restart "$name"
wait_healthy
test "$(curl -fsS "$api/state/automation-state/event-5")" = "[2]"
echo "state survived a sidecar restart"
