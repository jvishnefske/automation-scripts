#!/bin/sh
# Bare-metal install (Raspberry Pi / Debian). Containers use deploy/ instead.
# Database credentials are read from config.ini; nothing secret lives in this script.
set -eu

CONFIG="${AUTOMATION_CONFIG:-config.ini}"
SERVICE_USER="${SERVICE_USER:-automation}"

ini_get() {
    # ini_get SECTION KEY: print the value of KEY in [SECTION] of $CONFIG
    ini_section=$1
    ini_key=$2
    awk -F '=' -v section="[$ini_section]" -v key="$ini_key" '
        $0 == section { in_section = 1; next }
        /^\[/ { in_section = 0 }
        in_section && $1 ~ "^[[:space:]]*" key "[[:space:]]*$" {
            sub(/^[^=]*=[[:space:]]*/, ""); print; exit
        }' "$CONFIG"
}

sql_string() {
    # sql_string VALUE: quote VALUE as a MariaDB string literal (backslashes and quotes escaped).
    sql_value=$1
    printf "'%s'" "$(printf '%s' "$sql_value" | sed -e 's/\\/\\\\/g' -e "s/'/''/g")"
}

db_sql() {
    # db_sql NAME USER PASSWORD: SQL that recreates the database and its user. Values only
    # ever appear as quoted literals; identifiers are built with QUOTE()/backticks.
    db_name=$1
    db_user=$2
    db_pass=$3
    cat <<SQL
SET @db = $(sql_string "$db_name");
SET @user = $(sql_string "$db_user");
SET @pass = $(sql_string "$db_pass");
SET @ident = CONCAT('\`', REPLACE(@db, '\`', '\`\`'), '\`');
SET @s = CONCAT('DROP DATABASE IF EXISTS ', @ident); PREPARE q FROM @s; EXECUTE q;
SET @s = CONCAT('CREATE DATABASE ', @ident, ' DEFAULT CHARACTER SET utf8mb4'); PREPARE q FROM @s; EXECUTE q;
SET @s = CONCAT('DROP USER IF EXISTS ', QUOTE(@user), '@localhost'); PREPARE q FROM @s; EXECUTE q;
SET @s = CONCAT('CREATE USER ', QUOTE(@user), '@localhost IDENTIFIED BY ', QUOTE(@pass)); PREPARE q FROM @s; EXECUTE q;
SET @s = CONCAT('GRANT ALL ON ', @ident, '.* TO ', QUOTE(@user), '@localhost'); PREPARE q FROM @s; EXECUTE q;
FLUSH PRIVILEGES;
SQL
}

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
sudo apt-get install -y mariadb-server python3-venv pipenv
git submodule sync
git submodule update --init --recursive
pipenv install --deploy

if ask "Drop and install database"; then
    DB_NAME="$(ini_get database name)"
    DB_USER="$(ini_get database username)"
    DB_PASS="$(ini_get database password)"
    if [ -z "$DB_NAME" ] || [ -z "$DB_USER" ] || [ -z "$DB_PASS" ]; then
        echo "Set [database] name, username and password in $CONFIG first" \
             "(generate a password with: openssl rand -base64 24)." >&2
        exit 1
    fi
    db_sql "$DB_NAME" "$DB_USER" "$DB_PASS" | sudo mysql -uroot
fi

if ask "Install and enable service"; then
    id "$SERVICE_USER" >/dev/null 2>&1 || sudo useradd --system --home-dir "$PWD" --shell /usr/sbin/nologin "$SERVICE_USER"
    sudo chown -R "$SERVICE_USER" "$PWD"
    sudo chmod 0600 "$CONFIG"
    VENV_PYTHON="$(pipenv --py)"
    sed -e "s|@WORKDIR@|$PWD|g" -e "s|@PYTHON@|$VENV_PYTHON|g" -e "s|@USER@|$SERVICE_USER|g" \
        automation-scripts.service | sudo tee /etc/systemd/system/automation-scripts.service >/dev/null
    sudo systemctl daemon-reload
    sudo systemctl enable automation-scripts.service
    echo "Start it with: sudo systemctl start automation-scripts.service"
fi

echo "Done!"
