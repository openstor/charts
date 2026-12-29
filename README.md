# OpenStor Charts

<div align="center">

[![OpenStor Charts banner](./.github/openstor-charts-banner.svg)](https://github.com/openstor/charts)

</div>

Helm charts for [OpenStor](https://github.com/openstor/openstor). Full documentation is published at [openstor.dev/topics/charts/](https://openstor.dev/topics/charts/). The chart deploys
the OpenStor server in a single namespace: one StatefulSet, one headless Service for
stable pod DNS, one client Service, and optional PodDisruptionBudget.

It is intentionally not a Kubernetes operator: OpenStor has static endpoint lists,
no CRDs, and its data layout lives on the drives. It also does not bundle the
[OpenStor Migrator](https://github.com/openstor/migrator); see [Migration](#migration).

## Install

Create the root credentials Secret first. OpenStor requires the same saved root
credentials on every server and across restarts; the chart never generates or rotates
them.

```sh
kubectl create namespace openstor
kubectl -n openstor create secret generic openstor-root \
  --from-literal=OPENSTOR_ROOT_USER=openstor \
  --from-literal=OPENSTOR_ROOT_PASSWORD='change-me'
```

Install from the OCI registry:

```sh
helm install openstor oci://ghcr.io/openstor/charts/openstor \
  --namespace openstor \
  --set auth.existingSecret=openstor-root
```

Or from a checkout:

```sh
helm install openstor ./charts/openstor \
  --namespace openstor \
  --set auth.existingSecret=openstor-root
```

The default values deploy a 4-node distributed Erasure cluster with one drive per node.

## Topology

There is no separate `single`/`distributed` mode. The OpenStor server derives the
setup type from its endpoint arguments, and the chart renders them from three values:

| Value | Meaning |
| --- | --- |
| `server.replicas` | Pods (nodes) per server pool |
| `server.pools` | Number of OpenStor server pools |
| `server.drivesPerNode` | Drives mounted into every pod |

- `pools=1, replicas=1, drivesPerNode=1` renders the local path `/data` (single-node FS).
- Any other combination renders `http(s)://<release>-{begin...end}.<release>-headless.<ns>.svc.<clusterDomain>:9000/data` per pool, with `/data/{0...N-1}` when `drivesPerNode > 1`.
- Total StatefulSet replicas is `pools * replicas`; pool `i` owns the contiguous pod
  index range `[i*replicas, (i+1)*replicas-1]`.
- Each pool must have between 4 and 16 drives per erasure set; the chart fails closed
  on combinations the server cannot initialize.

Example, 4 nodes with 4 drives each:

```yaml
server:
  replicas: 4
  pools: 1
  drivesPerNode: 4
persistence:
  size: 2Ti
```

### Pool immutability and capacity expansion

An initialized server pool's endpoint count, order and drive layout are recorded on
the drives. **Never change `server.replicas` or `server.drivesPerNode` for an existing
pool.** To add capacity, append a new pool while keeping every existing pool's values
unchanged:

```yaml
server:
  replicas: 4        # pods per pool, unchanged for existing pools
  pools: 2           # pool 0: pods 0..3, pool 1: pods 4..7
  drivesPerNode: 4   # unchanged for existing pools
```

Restart all pods afterwards so every node receives the complete endpoint list. That
restart is a planned maintenance operation; the chart does not claim zero downtime.

## Storage and data safety

- Persistent drives use `volumeClaimTemplates` (`data-0..N-1`) with `persistence.enabled: true` (default).
- `persistentVolumeClaimRetentionPolicy` is `Retain` for both deletion and scale-down, so
  `helm uninstall` leaves the data volumes in place.
- Set `persistence.enabled: false` only for disposable test deployments; it uses `emptyDir`
  and loses data when a pod is removed.

## TLS

```yaml
tls:
  enabled: true
  existingSecret: openstor-tls   # keys: public.crt, private.key (optional CAs/)
```

The Secret is mounted at `/etc/openstor/certs`. Every pod needs a certificate valid for
its pod DNS name, typically a wildcard certificate. Endpoint arguments and probes switch
to HTTPS automatically.

### cert-manager

The chart has an optional cert-manager integration, disabled by default. It requires
cert-manager CRDs in the cluster and `tls.enabled: true`, and is mutually exclusive with
`tls.existingSecret`. The chart is namespaced and creates only namespaced `Issuer` and
`Certificate` resources; reference an existing `Issuer` or `ClusterIssuer` through
`tls.certManager.issuerRef` instead of creating cluster-scoped resources.

cert-manager writes `tls.crt`, `tls.key`, and (when the issuer provides one) `ca.crt`.
The chart projects the generated Secret into the server certs directory as
`public.crt` from `tls.crt`, `private.key` from `tls.key`, and mounts `ca.crt` under
`/etc/openstor/certs/CAs`. The existing `tls.existingSecret` path is unchanged.

#### Self-signed with a local CA

`mode: selfSigned` renders a `SelfSigned` Issuer, a self-signed CA `Certificate` and
Secret, a CA `Issuer`, and the server `Certificate`. The server certificate Secret
includes `ca.crt`, which is mounted into `CAs/` for peer trust.

```yaml
tls:
  enabled: true
  certManager:
    enabled: true
    mode: selfSigned
    certificate:
      dnsNames:
        - openstor-openstor.openstor.svc.cluster.local
        - openstor-openstor-headless.openstor.svc.cluster.local
        - "*.openstor-openstor-headless.openstor.svc.cluster.local"
```

The wildcard covers per-pod headless names such as
`openstor-openstor-0.openstor-openstor-headless.openstor.svc.cluster.local`. Clients that
connect directly to OpenStor must trust `ca.crt` from the server Secret (or the CA
Secret, default `<release>-openstor-ca`). The separately deployed OpenStor Dashboard can
consume the same certificate/CA through its own `--tls-cert`, `--tls-key`, `--s3-ca`,
and `--admin-ca` flags; this chart does not deploy dashboard resources.

#### ACME

`mode: acme` renders an ACME `Issuer` and the server `Certificate`. Set
`tls.certManager.certificate.dnsNames` explicitly. Wildcard and per-pod/headless DNS SANs
require a DNS-01 solver; HTTP-01 cannot issue wildcard certificates. Add the exact
per-pod or headless names you need to `dnsNames` and configure a DNS-01 solver for their
zone:

```yaml
tls:
  enabled: true
  certManager:
    enabled: true
    mode: acme
    acme:
      email: ops@example.com
      server: https://acme-v02.api.letsencrypt.org/directory
      privateKeySecretRef: openstor-acme-account-key
      solvers:
        - dns01:
            cloudDNS:
              project: my-project
              serviceAccountSecretRef:
                name: clouddns-service-account
                key: service-account.json
    certificate:
      dnsNames:
        - s3.example.com
        - "*.s3.example.com"
        - "*.openstor-headless.openstor.svc.cluster.local"
```

A public ACME CA such as Let's Encrypt cannot validate cluster-local
`.svc.cluster.local` names. Use `selfSigned` for internal distributed peer certificates,
or only list per-pod/headless names when your ACME server and DNS can actually validate
them (for example with split-horizon DNS or an internal ACME endpoint). HTTP-01 is only
usable for non-wildcard, externally reachable names.

To use an existing issuer (for example an externally managed `ClusterIssuer` or a
cloud DNS-01 issuer), set `issuerRef` and omit `acme.email`; the chart then renders only
the server `Certificate`:

```yaml
tls:
  enabled: true
  certManager:
    enabled: true
    mode: acme
    issuerRef:
      name: letsencrypt-dns01
      kind: ClusterIssuer
    certificate:
      dnsNames:
        - s3.example.com
        - "*.s3.example.com"
```

The chart fails closed when `tls.enabled` is false with cert-manager enabled, when
`tls.existingSecret` and cert-manager are both set, when the mode is invalid, when
`dnsNames` is empty, or when an ACME issuer would be created without `email` or an
`issuerRef.name`.

## Upgrades

`updateStrategy.type` defaults to `OnDelete`. OpenStor requires the same version on all
participating nodes and documents no rolling upgrade procedure for distributed
deployments, so treat version changes as planned maintenance and delete pods one at a
time. Set `updateStrategy.type=RollingUpdate` only if you have verified that it is safe
for your topology.

Health endpoints used by the probes:

- `/openstor/health/live` (startup and liveness)
- `/openstor/health/ready` (readiness)

They report process health only. Use `/openstor/health/cluster` and
`/openstor/health/cluster/read` for distributed quorum checks.

## Migration

This chart deploys only the server. Migrating existing MinIO data is a whole-cluster,
offline operation performed by the standalone AGPL-3.0 `migrator` tool before the server
starts. Because the migrator requires all source drives in one process, a per-pod
`initContainer` cannot perform a multi-node conversion; run the migrator offline or as a
dedicated one-shot Job that mounts all source volumes, following the migrator
repository's runbook. The migrator already refuses to convert any drive that contains
`.openstor.sys`, so already-converted data cannot be converted twice.

## Development

```sh
helm lint charts/openstor --set auth.existingSecret=openstor-root
helm template test charts/openstor --set auth.existingSecret=openstor-root
python3 -m unittest discover -s tests/chart -p 'test_*.py' -v
```

Chart versions are released from tags `v<major>.<minor>.<patch>` and pushed to
`oci://ghcr.io/openstor/charts/openstor` (OCI registry path
`ghcr.io/openstor/charts/openstor`). The release workflow pins `appVersion` to the
latest published stable OpenStor release (`RELEASE.YYYY-MM-DDTHH-MM-SSZ`); a
`workflow_dispatch` run with `chart_version` creates the tag when missing and
can pass an explicit `server_tag`. Chart templates are not published as canary
builds: use a released chart with `--set image.tag=canary` to test the latest
server image, and the kind E2E workflow covers chart changes on every PR.

### End-to-end tests

`.github/workflows/e2e.yml` creates a kind cluster with Podman on every pull
request and runs the chart against the `canary` server image
(`ghcr.io/openstor/openstor:canary`, which tracks the latest `main` build). Each
matrix job covers one topology:

- `single-node-fs`: FS layout with a PVC, survives pod restart
- `distributed-erasure`: chart defaults (4 pods, 4-drive erasure set) plus PDB
- `multi-pool`: 2 pools of 4 pods with separate endpoint ranges
- `multi-drive-empty-dir`: 4 emptyDir drives per pod, heals after pod restart
- `single-node-fs-tls`: HTTPS listener with a generated certificate Secret

Every case verifies probes, rendered endpoint arguments and S3 data operations
(bucket CRUD, multipart upload, copy, listing and post-restart reads). Run a case
locally against kind with Podman:

```sh
systemd-run --scope --user -p Delegate=yes \
  env KIND_EXPERIMENTAL_PROVIDER=podman kind create cluster --name openstor-e2e
python3 -m pip install -r tests/e2e/requirements.txt
IMAGE_TAG=canary tests/e2e/run.sh distributed-erasure
```

Rootful Podman works the same way (`sudo env KIND_EXPERIMENTAL_PROVIDER=podman
kind create cluster ...`). `IMAGE_REPOSITORY`, `IMAGE_TAG`,
`IMAGE_PULL_POLICY` and `PYTHON` can override the defaults for local testing.
Evidence and failure diagnostics are written to `artifacts/e2e/<case>/`.
