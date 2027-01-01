# OpenStor Charts

<div align="center">

[![OpenStor Charts banner](./.github/openstor-charts-banner.svg)](https://github.com/openstor/charts)

</div>

Helm charts for [OpenStor](https://github.com/openstor/openstor). Full documentation is published at [openstor.dev/topics/charts/](https://openstor.dev/topics/charts/). The chart deploys
the OpenStor server in a single namespace: one StatefulSet, one headless Service for
stable pod DNS, one S3 client Service, and optional Console Service, Ingress, and
PodDisruptionBudget. The optional Admin + Console listener runs in the same server
container; there is no standalone browser application or bootstrap job.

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
Secret, default `<release>-openstor-ca`). Include the Console Service or direct public
DNS name in `dnsNames` when the Console uses this certificate.

`selfSigned` is the only chart-managed mode. Public ACME certificates terminate at the
external Gateway/Ingress, not on internal StatefulSet pods. To reference an existing
internal cert-manager `Issuer` or `ClusterIssuer`, set `issuerRef`; the chart then renders
only the server `Certificate`:

```yaml
tls:
  enabled: true
  certManager:
    enabled: true
    mode: selfSigned
    issuerRef:
      name: internal-ca
      kind: ClusterIssuer
    certificate:
      dnsNames:
        - openstor-openstor.openstor.svc.cluster.local
        - openstor-openstor-console.openstor.svc.cluster.local
        - "*.openstor-openstor-headless.openstor.svc.cluster.local"
```

The chart fails closed when `tls.enabled` is false with cert-manager enabled, when
`tls.existingSecret` and cert-manager are both set, when the mode is not `selfSigned`,
when `dnsNames` is empty, or when self-signed issuer creation is disabled without an
`issuerRef.name`.

## Admin and Console

Set `console.enabled=true` to add `--console-address :9001` to the OpenStor container.
This one native management listener serves the Admin API and the embedded Console UI/API;
the S3 listener and S3 Service serve neither. Root, enabled native IAM users, and OIDC
users sign in with their normal server-side permissions. No IAM bootstrap job is needed.

The chart creates `<fullname>-console` and consistently selects only
`statefulset.kubernetes.io/pod-name: <fullname>-0`, including single-pod deployments.
This gives distributed deployments one deterministic management endpoint. OIDC
transactions and node-local management tasks require this fixed endpoint. Ingress
session affinity does not create distributed session state and must not be used as a
substitute for the pod-0 Service.

Both `console.publicURL` and `console.s3PublicURL` are required HTTPS (`https://`)
origins whenever the Console is enabled. `publicURL` is the stable browser origin for
the Admin API and Console; `s3PublicURL` is the stable browser-direct S3/STS origin and
is also used for presigned sharing links. Browsers must be able to reach both origins
directly, and the S3/STS certificate must match the `s3PublicURL` host.

For direct HTTPS, enable `tls` with an existing certificate Secret or the internal
self-signed CA. The same mounted certificate directory is passed through
`--console-certs-dir`. For public TLS termination at a Gateway/Ingress, leave the
internal Console cleartext only when all trusted proxy source addresses are explicit:

```yaml
console:
  enabled: true
  publicURL: https://console.example.com
  s3PublicURL: https://s3.example.com
  trustedProxies:
    - 10.0.0.0/8
    - fd00::/8
  ingress:
    enabled: true
    className: nginx
    hosts:
      - host: console.example.com
        paths:
          - path: /
            pathType: Prefix
    tls:
      - secretName: console-public-tls
        hosts:
          - console.example.com
```

`publicURL` sets `OPENSTOR_CONSOLE_PUBLIC_URL`, `s3PublicURL` sets
`OPENSTOR_CONSOLE_S3_PUBLIC_URL`, and `trustedProxies` sets
`OPENSTOR_CONSOLE_TRUSTED_PROXIES`. `sessionDuration` sets
`OPENSTOR_CONSOLE_SESSION_DURATION` (default `3600` seconds, allowed range
`900`-`43200`), and `maxSessionsPerParent` sets
`OPENSTOR_IAM_MAX_SESSIONS_PER_PARENT` (default `64`, allowed range `1`-`1024`). The
proxy must send exactly one `X-Forwarded-Proto: https` and preserve the configured public
host (or send one matching `X-Forwarded-Host`). A cleartext non-loopback Console fails
closed without both trusted proxies and an HTTPS public URL. Use non-default root
credentials before any non-loopback exposure. `console.service` controls the dedicated
Service type, port, and annotations; `console.ingress` optionally renders an Ingress
targeting that pod-0 Service.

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
