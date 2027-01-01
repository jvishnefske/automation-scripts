#!/bin/sh
# Bare-metal install (Raspberry Pi / Debian). Containers use deploy/ instead.
set -eu

CONFIG="${AUTOMATION_CONFIG:-config.ini}"
SERVICE_USER="${SERVICE_USER:-automation}"
DAPR_VERSION="${DAPR_VERSION:-1.19.3}"

ask() {
    question=$1
    printf '%s [Y/n]: ' "$question"
    read -r response
    [ -z "$response" ] || [ "$response" = "Y" ] || [ "$response" = "y" ]
}

if [ ! -f "$CONFIG" ]; then
    echo "Create $CONFIG from example_config.ini first." >&2
    exit 1
fi

sudo apt-get update
sudo apt-get install -y curl python3-venv pipenv
git submodule sync
git submodule update --init --recursive
pipenv install --deploy

if ask "Install the Dapr sidecar (daprd $DAPR_VERSION)"; then
    daprd="daprd_linux_$(dpkg --print-architecture | sed 's/armhf/arm/').tar.gz"
    downloads="$(mktemp -d)"
    for file in "$daprd" "$daprd.sha256"; do
        curl -fsSL --proto '=https' -o "$downloads/$file" \
            "https://github.com/dapr/dapr/releases/download/v$DAPR_VERSION/$file"
    done
    (cd "$downloads" && sha256sum -c "$daprd.sha256")
    sudo tar -C /usr/local/bin -xzf "$downloads/$daprd" daprd
fi

if ask "Install and enable service"; then
    id "$SERVICE_USER" >/dev/null 2>&1 || sudo useradd --system --home-dir "$PWD" --shell /usr/sbin/nologin "$SERVICE_USER"
    [ -f dapr.env ] || (umask 077 && echo "DAPR_API_TOKEN=$(openssl rand -hex 32)" > dapr.env)
    sudo chown -R "$SERVICE_USER" "$PWD"
    sudo chmod 0600 "$CONFIG"
    VENV_PYTHON="$(pipenv --py)"
    for unit in automation-scripts-dapr.service automation-scripts.service; do
        sed -e "s|@WORKDIR@|$PWD|g" -e "s|@PYTHON@|$VENV_PYTHON|g" -e "s|@USER@|$SERVICE_USER|g" \
            "$unit" | sudo tee "/etc/systemd/system/$unit" >/dev/null
    done
    sudo systemctl daemon-reload
    sudo systemctl enable automation-scripts-dapr.service automation-scripts.service
    echo "Start it with: sudo systemctl start automation-scripts.service"
fi

echo "Done!"
