# OpenStor Charts Engineering Guide

This repository contains the namespaced Helm chart for the OpenStor server.

## Documentation ownership

User-facing documentation for OpenStor Charts lives in the sibling `openstor/website` repository under `content/topics/charts.md` and `content/topics/kubernetes.md`, published at https://openstor.dev/topics/charts/. Update the website documentation in the same change when chart values, topology rules, storage behavior, upgrade behavior, or limits change.

This repository keeps the chart, `README.md`, and release tooling.

## Chart rules

- One namespaced Helm chart for the server only. Do not add an operator, CRDs, or migrator jobs.
- The server derives single-node FS and distributed Erasure from endpoint arguments; keep the unified `server.replicas`, `server.pools`, and `server.drivesPerNode` configuration.
- An initialized server pool is immutable. Never render or document resizing an existing pool; capacity expansion appends a pool.
- The chart must fail closed on invalid erasure topologies and missing required secrets.
- Keep cert-manager integration optional and namespaced: never enable it by default, render only namespaced `Issuer`/`Certificate` resources, support referencing an existing `Issuer` or `ClusterIssuer` via `issuerRef`, and fail closed on invalid TLS/cert-manager combinations. Preserve the `tls.existingSecret` path.
- Only reference images from the canonical registry (`ghcr.io/openstor/...`).
- Always include the explicit `ghcr.io/` host in image references (`ghcr.io/openstor/openstor`). Never use hostless Docker Hub-style names or depend on Docker Hub publication.

## Release rules

- Helm chart versions and tags are strict SemVer: `version: MAJOR.MINOR.PATCH` and tag `vMAJOR.MINOR.PATCH`. Never use OpenStor `RELEASE.*` timestamp tags as chart versions; Helm requires SemVer.
- `appVersion` pins the matching published OpenStor server `RELEASE.YYYY-MM-DDTHH-MM-SSZ` release tag.
- When asked to release without a version number, infer the next unused SemVer automatically from `Chart.yaml`, existing Git tags, and published OCI versions. Use a patch bump by default, a minor bump for backward-compatible chart additions, and a major bump for breaking chart changes. Update `Chart.yaml` before creating the tag.
- Publish and verify the chart at `oci://ghcr.io/openstor/charts/openstor`. The GitHub release title and tag are the chart SemVer tag `vX.Y.Z`.

## Verification

```sh
helm lint charts/openstor --set auth.existingSecret=openstor-root
helm template test charts/openstor --set auth.existingSecret=openstor-root
```

If a check was not run, report it as "not verified", never as "passed".
