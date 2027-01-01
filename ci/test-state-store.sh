#!/bin/sh
# Run tests_integration against the Dapr sidecar with the image, command, user and component that
# deploy/ uses, then check that the state is still there after the sidecar restarts.
set -eu
name=automation-state-test
api=http://127.0.0.1:3500/v1.0

setting() { sed -n "s/^$1=//p" deploy/automation-scripts-dapr.container; }
wait_healthy() { curl -fsS --retry 30 --retry-delay 1 --retry-all-errors "$api/healthz/outbound" || podman logs "$name"; }

trap 'podman rm --force "$name" >/dev/null; podman volume rm "$name" >/dev/null' EXIT
setting Exec | xargs podman run --detach --name "$name" --network host --read-only --cap-drop ALL \
    --user "$(setting User)" --volume "$name:/var/lib/automation-scripts:U" \
    --volume "$PWD/deploy/statestore.yaml:/components/statestore.yaml:ro" "$(setting Image)"
wait_healthy
pytest tests_integration
podman restart "$name"
wait_healthy
test "$(curl -fsS "$api/state/automation-state/event-5")" = "[2]"
echo "state survived a sidecar restart"
