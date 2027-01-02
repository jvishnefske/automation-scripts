#!/bin/sh
# Writes the *.env files flux/makeict-preview/kustomization.yaml turns into Secrets, with a
# fresh random password each: the keys CloudNativePG puts in <cluster>-app, for a database
# that lives only as long as the preview cluster. Usage: gen-preview-secrets.sh [out-dir]
set -eu

out=${1:-$(dirname "$0")}
umask 077

random_password() {
    od -An -N24 -tx1 /dev/urandom | tr -d ' \n'
}

app_secret() {
    cluster=$1
    owner=$2 # role and database share the name, as in flux/makeict-db
    printf 'username=%s\npassword=%s\nhost=%s-rw\nport=5432\ndbname=%s\n' \
        "$owner" "$(random_password)" "$cluster" "$owner" > "$out/$cluster-app.env"
}

app_secret talk-pg discourse
app_secret wiki-pg wiki
printf 'password=%s\n' "$(random_password)" > "$out/preview-pg-superuser.env"
