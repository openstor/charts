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
- Only reference images from the canonical registry (`ghcr.io/openstor/...`).

## Verification

```sh
helm lint charts/openstor --set auth.existingSecret=openstor-root
helm template test charts/openstor --set auth.existingSecret=openstor-root
```

If a check was not run, report it as "not verified", never as "passed".
