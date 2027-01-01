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

Non-secret settings live in `app/config.ini`. A Dapr sidecar container in the
same pod keeps the scripts' state on the PVC (`app/statestore.yaml`); the cluster itself needs no Dapr.
## makeict.org services on an mvc (Istio) cluster

`makeict/` deploys `www`, `talk` (Discourse) and `wiki` (MediaWiki) into namespace `makeict`
with sidecar injection, STRICT mTLS, and an Istio `Gateway`/`VirtualService`/`DestinationRule`
per service. `bootstrap/makeict-mesh.yaml` follows the same signed artifact as above, with
`dependsOn: mvc-infra` (the mvc platform: `mvc bootstrap`). It does not replace `app/` or `deploy/`.

- Images are pinned in `makeict/kustomization.yaml` and are **unverified assumptions**.
- Databases: `makeict-db/` runs PostgreSQL for `talk` and `wiki` with CloudNativePG (3 instances,
  synchronous replication). The operator generates each password at provisioning into
  `talk-pg-app` / `wiki-pg-app`; the apps read them with `secretKeyRef`, so there is no database
  secret to create by hand and none in git. Prerequisite: a Flux Kustomization `cnpg-operator`
  installing the operator from minimal-viable-cloud (`manifests/examples/cnpg-postgres/operator`,
  server-side apply). DB pods are not mesh-injected (apps exclude port 5432 from the sidecar).
  MediaWiki runs on PostgreSQL; its schema is created on first start by an initContainer.
- Redis for `talk` is a small non-persistent in-bundle cache. SMTP settings go in the optional
  Secret `makeict-talk-env`.
- Backups/PITR are not configured (they need an object store): data is not durable until added.
- `mvc preview` cannot boot `talk`/`wiki` (no CNPG CRDs in kind), so their Cloud Status stays red.
- Screenshots by Istio service name (`talk.png`, `www.png`, `wiki.png`), browsing the in-mesh
  host, not `*.makeict.org`: `SCREENSHOT_INGRESS_ADDR=127.0.0.1 SCREENSHOT_INGRESS_PORT=8080 bash screenshots/capture.sh screenshots/sites.tsv`.

Run only one of the Podman host (`deploy/`) or the cluster at a time: two Dispatchers would double-send mail.
