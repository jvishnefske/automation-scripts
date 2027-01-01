# Deploying automation-scripts (gitless GitOps)

Hosts never `git clone` this repository. What runs is published by
`.github/workflows/publish.yml` from the default branch (`master`) and signed keylessly with cosign:

| Artifact | What it is |
| --- | --- |
| `ghcr.io/jvishnefske/automation-scripts:main` (+ `:sha-<commit>`) | the image (`python Dispatcher.py`) |
| `ghcr.io/jvishnefske/automation-scripts-deploy:main` (+ `:sha-<commit>`) | this `deploy/` directory |

Signing identity (issuer `https://token.actions.githubusercontent.com`):
`https://github.com/jvishnefske/automation-scripts/.github/workflows/publish.yml@refs/heads/master`

## Flow

1. A merge to `master` runs CI, then builds, pushes and signs the image and pushes and signs
   `deploy/` as an OCI artifact (`oras push`).
2. `automation-scripts-pull.timer` runs `pull.sh` every 15 minutes on the host: it resolves
   both `:main` tags, `cosign verify`s both digests against the identity above, `oras pull`s
   the verified bundle, installs the quadlet with `Image=` pinned to the verified digest, and
   restarts `automation-scripts.service` only when something changed.

## Configuration

- `/etc/makeict/automation-scripts.ini`: the non-secret settings in the `example_config.ini`
  layout (thresholds, template paths, time zone, server names). Leave secrets empty.
- `/etc/makeict/automation-scripts.env` (mode 0600): secrets as
  `AUTOMATION__<SECTION>__<OPTION>` (see `automation-scripts.env.example`).
- `/etc/makeict/automation-scripts-statestore.yaml`: where the Dapr sidecar
  (`automation-scripts-dapr.container`) keeps state, by default `state.db` in the
  `automation-scripts-state` volume. The sidecar only answers the scripts' own container.

The container runs read-only, as uid 10001, with `UserNS=auto`, no capabilities and
`no-new-privileges`.

## One-time host setup

```sh
# tools: podman >= 4.4, cosign, oras
install -d -m 0700 /etc/makeict
install -m 0644 ../example_config.ini /etc/makeict/automation-scripts.ini         # edit; no secrets
install -m 0600 automation-scripts.env.example /etc/makeict/automation-scripts.env  # fill in secrets
install -m 0644 statestore.yaml /etc/makeict/automation-scripts-statestore.yaml
install -D -m 0755 pull.sh /usr/local/libexec/makeict/automation-scripts-pull.sh
install -m 0644 automation-scripts-pull.service automation-scripts-pull.timer /etc/systemd/system/
grep -q '^containers:' /etc/subuid || usermod --add-subuids 2147483647-2147549182 --add-subgids 2147483647-2147549182 containers
systemctl daemon-reload && systemctl enable --now automation-scripts-pull.timer
```

Manual tools run from the same image, e.g.
`podman run --rm --env-file /etc/makeict/automation-scripts.env -v /etc/makeict/automation-scripts.ini:/etc/automation-scripts/config.ini:ro -v "$PWD:/out" -w /out ghcr.io/jvishnefske/automation-scripts:main python /app/PayCalc.py --output-dir .`
(the output directory has to be inside the working directory).

## Moving from the MariaDB version

Import the old records first, and only then install `automation-scripts-statestore.yaml`: without
it the sidecar doesn't start, and the scripts stop before they mail anyone.

```sh
mariadb -N --raw automation_scripts > state.json <<'SQL'
SET SESSION group_concat_max_len = 1073741824;
SELECT JSON_ARRAYAGG(JSON_OBJECT('key', k, 'value', JSON_COMPACT(v))) FROM (
  SELECT CONCAT('registration-', REGISTRATION_ID) AS k, JSON_OBJECT('first_name', FIRST_NAME,
    'last_name', LAST_NAME, 'email', EMAIL, 'user_id', USER_ID) AS v FROM UNPAID_REGISTRATIONS
  UNION ALL SELECT CONCAT('event-', EVENT_ID), CONCAT('[', CONCAT_WS(',', IF(INITIAL_NAG_SENT, 1, NULL),
    IF(MIDDLE_NAG_SENT, 2, NULL), IF(FINAL_NAG_SENT, 3, NULL)), ']') FROM EVENT_CHECKINS) AS old
SQL
jq -R '{key: "survey-\(.)", value: true}' followup_processed.txt | jq -s . > surveys.json
podman run --detach --rm --name state-import --publish 127.0.0.1:3500:3500 --user 10001 \
  --volume "$PWD/statestore.yaml:/components/statestore.yaml:ro" \
  --volume automation-scripts-state:/var/lib/automation-scripts:U \
  docker.io/daprio/daprd:1.19.3 /daprd --app-id automation-scripts --resources-path /components
for file in state.json surveys.json; do
    curl -fsS --retry 9 --retry-all-errors --json "@$file" http://127.0.0.1:3500/v1.0/state/automation-state
done
podman stop state-import
```

## Podman signature policy and auto-update

`policy.json` and `registries.d/ghcr.io-jvishnefske.yaml` are fragments for
`/etc/containers/`. Podman's `sigstoreSigned` Fulcio check only takes an e-mail subject
(`subjectEmail`), while GitHub Actions certificates carry the workflow URI, so the policy
cannot express this identity on current Podman; `pull.sh` is therefore the enforcement
point and pins verified digests (`PIN_DIGESTS=1`, default). Where the host's Podman can
verify URI subjects, set `PIN_DIGESTS=0`: the quadlet keeps `Image=...:main` with
`AutoUpdate=registry` and `podman-auto-update.timer` updates it under the policy.

## Branch and tag names

Releases are signed by `publish.yml` running on `master`, this repository's default branch;
`pull.sh` checks for that branch (`BRANCH=master`). The image and bundle tag `:main` simply
means "the current release". If the default branch is renamed to `main`, update the
`branches:` filter in `publish.yml`, `BRANCH` in `pull.sh` and the identity in `policy.json`.
