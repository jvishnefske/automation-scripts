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
- State (`followup_processed.txt`) lives in the `automation-scripts-state` volume.
- The registration monitor needs the MariaDB/MySQL database named in `[database]`.

The container runs read-only, as uid 10001, with `UserNS=auto`, no capabilities and
`no-new-privileges`.

## One-time host setup

```sh
# tools: podman >= 4.4, cosign, oras
install -d -m 0700 /etc/makeict
install -m 0644 ../example_config.ini /etc/makeict/automation-scripts.ini         # edit; no secrets
install -m 0600 automation-scripts.env.example /etc/makeict/automation-scripts.env  # fill in secrets
install -D -m 0755 pull.sh /usr/local/libexec/makeict/automation-scripts-pull.sh
install -m 0644 automation-scripts-pull.service automation-scripts-pull.timer /etc/systemd/system/
grep -q '^containers:' /etc/subuid || usermod --add-subuids 2147483647-2147549182 --add-subgids 2147483647-2147549182 containers
systemctl daemon-reload && systemctl enable --now automation-scripts-pull.timer
```

Manual tools run from the same image, e.g.
`podman run --rm --env-file /etc/makeict/automation-scripts.env -v /etc/makeict/automation-scripts.ini:/etc/automation-scripts/config.ini:ro -v "$PWD:/out" -w /out ghcr.io/jvishnefske/automation-scripts:main python /app/PayCalc.py --output-dir .`
(the output directory has to be inside the working directory).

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
