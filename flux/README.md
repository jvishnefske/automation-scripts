# Flux delivery

Same gitless flow as `deploy/` (Podman hosts), for a k3s/Kubernetes cluster running Flux.

1. A merge to `master` builds and cosign-signs the image, then rewrites `images[].digest` in
   `flux/app/kustomization.yaml` to that digest, pushes `flux/` with `flux push artifact` to
   `ghcr.io/jvishnefske/automation-scripts-flux` and signs it (`publish.yml`, job `flux-artifact`).
2. The cluster's `OCIRepository` (`bootstrap/automation-scripts.yaml`) verifies that signature
   against the workflow identity and the `Kustomization` applies `app/`. No git credentials on the cluster.
3. Rollback: retag `:main` to an earlier `sha-<commit>` artifact, or pin `ref.tag` to it.

## Cluster setup (once)

```sh
kubectl create namespace automation-scripts
kubectl -n automation-scripts create secret generic automation-scripts-env \
  --from-env-file=automation-scripts.env      # AUTOMATION__SECTION__OPTION=value, never committed
kubectl apply -f flux/bootstrap/automation-scripts.yaml
```

Non-secret settings live in `app/config.ini`. The registration monitor needs a MariaDB
reachable at `[database] host`; it is not part of this bundle.
## makeict.org services on an mvc (Istio) cluster

`makeict/` deploys `www`, `talk` (Discourse) and `wiki` (MediaWiki) into namespace `makeict`
with sidecar injection, STRICT mTLS, and an Istio `Gateway`/`VirtualService`/`DestinationRule`
per service. `bootstrap/makeict-mesh.yaml` follows the same signed artifact as above, with
`dependsOn: mvc-infra` (the mvc platform: `mvc bootstrap`). It does not replace `app/` or `deploy/`.

- Images are pinned by tag in `makeict/{www,talk,wiki}.yaml` and are **unverified assumptions**.
- PostgreSQL/Redis (talk) and MariaDB (wiki) are not included; secrets are created out of band.
- Screenshots by Istio service name (`talk.png`, `www.png`, `wiki.png`), browsing the in-mesh
  host, not `*.makeict.org`: `SCREENSHOT_INGRESS_ADDR=127.0.0.1 SCREENSHOT_INGRESS_PORT=8080 bash screenshots/capture.sh screenshots/sites.tsv`.

Run only one of the Podman host (`deploy/`) or the cluster at a time: two Dispatchers would double-send mail.
