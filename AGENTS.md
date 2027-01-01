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


## Pre-commit and release CI checklist (mandatory)

Run and record this checklist before every `git commit` and `git push`, and run the release pre-flight before choosing a version or dispatching `release.yml`. Unexecuted checks are `not verified`, never "passed". These rules come from actual chart CI/release failures in this repository.

### Failures already observed (never repeat them)

1. **Releasing `1.0.0` failed at `Reject existing chart version` AFTER the git tag `v1.0.0` had already been created and pushed.** GHCR OCI already contained version `1.0.0` even though the git repository had **zero git tags and zero GitHub releases** before dispatch. Because `release.yml` runs `Ensure release tag` before `Reject existing chart version`, checking only git tags left an orphan immutable git tag `v1.0.0` with no release.
2. **`Chart.yaml` on `main` and inside the git tag did not match the released version.** `release.yml` creates/ensures tag `vX.Y.Z` and only updates `Chart.yaml` `version`/`appVersion` in the runner workspace (without committing back to `main`). When `1.0.1` was released while `main` still had `version: 1.0.0`, the git tag `v1.0.1` pointed to a commit whose `Chart.yaml` still said `version: 1.0.0`. That violates this file's Release rules ("Update `Chart.yaml` before creating the tag") and "never move a pushed tag".
3. **Releasing a feature addition as a patch (`1.0.1`) instead of a minor bump.** Backward-compatible feature additions must bump minor (`1.1.0`), not patch (`1.0.1`).
4. **`Chart E2E` default `image_tag` is `canary`.** Running `charts` `ci.yml`/`e2e.yml` before the new server `docker.yml` canary image has been published to GHCR tests an older server image, masking server/chart integration bugs.

### Mandatory pre-commit commands

Run locally before committing/pushing chart, values, workflow, or test changes:

```sh
helm lint charts/openstor --set auth.existingSecret=openstor-root
helm template test charts/openstor --set auth.existingSecret=openstor-root >/dev/null
helm template test charts/openstor --set auth.existingSecret=openstor-root --set server.replicas=4 --set server.pools=2 --set server.drivesPerNode=4 --set tls.enabled=true --set tls.existingSecret=openstor-tls >/dev/null
helm template test charts/openstor --set auth.existingSecret=openstor-root --set console.enabled=true --set console.publicURL=https://console.example.com --set console.s3PublicURL=https://s3.example.com --set tls.enabled=true --set tls.existingSecret=openstor-tls >/dev/null
helm template test charts/openstor --set auth.existingSecret=openstor-root --set server.replicas=1 --set persistence.enabled=false >/dev/null
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests/chart -p "test_*.py"
```

Also run every non-cluster `run:` block in `.github/workflows/ci.yml` (especially `Validate chart (optional TLS, HTTP and topologies)`, `Validate chart (console disabled/enabled + invalid URL cases)`, image override, and values-schema steps) locally before pushing — they use only `helm` and `python3` and catch CI failures faster than waiting on runners. Before commit verify `git status --porcelain` has only intended files and stage all changed templates/values/tests/docs (`helm package` outputs `*.tgz` in temp dirs outside the repo, or delete them after checking).

### Template, selector, and Console value invariants

- `helm lint` and schema validation do not catch Service selectors that do not match rendered pod labels. Whenever adding or changing Services (e.g. `console.enabled` pod-0 Service), inspect `helm template` output and confirm every `spec.selector` label exists with the same value on the targeted `StatefulSet`/`Pod` metadata labels (including StatefulSet pod ordinal labels such as `statefulset.kubernetes.io/pod-name` only when the template actually sets or StatefulSet guarantees them — verify against live pods in `e2e.yml` `kind` runs).
- Console opt-in rules (`values.yaml` comments, `ci.yml` negative tests, website `charts.md`): `console.publicURL` and `console.s3PublicURL` must be bare `https://` origins without path/query/fragment (test both acceptance and negative rejection in `helm template`/`helm lint`); cleartext non-loopback Console additionally requires `console.trustedProxies` explicitly set or `tls.enabled=true` (`statefulset.yaml` fails closed otherwise), so positive `console.enabled=true` examples with non-loopback URLs must also pass `--set tls.enabled=true --set tls.existingSecret=openstor-tls` as CI `ci.yml` does, management listener uses `--console-address` (and `--console-certs-dir` when TLS), and S3 endpoint stays separate. Negative cases in `ci.yml` must fail `helm template` for the intended reason (check stderr message, not only non-zero exit).
- Keep `README.md` and sibling `website` EN/ZH `charts.md` synchronized with values, topology limits, secrets, upgrade behavior, and Console URL rules whenever chart values or behavior change. Never change cert-manager `v1.21.0` pin or provenance without explicit coordinated reason.

### Mandatory release pre-flight (run before every `release.yml` dispatch)

1. Decide `MAJOR.MINOR.PATCH` strictly by Release rules above: `version` SemVer `X.Y.Z` and tag `vX.Y.Z`; `appVersion` equal to an already published non-draft, non-prerelease server `RELEASE.YYYY-MM-DDTHH-MM-SSZ` tag (`release.yml` runs `buildscripts/resolve_chart_release.py` to verify `appVersion` matches `server_tag` input or `appVersion` pin). Backward-compatible features -> minor bump; fixes -> patch bump; default patch bump only when rules say so.
2. **Verify all THREE version namespaces are unused BEFORE dispatching `release.yml`** (git tag, GitHub release, GHCR OCI tag):
   ```sh
   set -euo pipefail
   V=<X.Y.Z>
   ! gh api "repos/openstor/charts/git/ref/tags/v$V" >/dev/null 2>&1 || { echo "git tag v$V exists"; false; }
   ! gh api "repos/openstor/charts/releases/tags/v$V" >/dev/null 2>&1 || { echo "GitHub release v$V exists"; false; }
   # Fail-closed GHCR OCI tag check via Registry API (network errors fail the command rather than passing):
   TOKEN="$(curl -fsSL 'https://ghcr.io/token?scope=repository:openstor/charts/openstor:pull' | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')"
   curl -fsSL -H "Authorization: Bearer $TOKEN" 'https://ghcr.io/v2/openstor/charts/openstor/tags/list?n=1000' \
     | python3 -c 'import sys,json; v=sys.argv[1]; tags=json.load(sys.stdin).get("tags") or []; assert v not in tags, f"OCI version {v} already exists on GHCR"' "$V"
   ```
   All three checks above are fail-closed (`set -e` or explicit `&&` chains — never append `|| true` that would mask network errors; in a non-`set -e` interactive shell, check exit codes explicitly).
3. **Update `Chart.yaml` `version` and `appVersion` in a commit on `main` BEFORE releasing.** Commit and push `Chart.yaml` (with `version: X.Y.Z`, `appVersion: "<server RELEASE tag>"`) to `main` first, confirm `ci.yml` and `e2e.yml` pass on that commit (and that `ghcr.io/openstor/openstor:<server_tag>` already exists on GHCR), then dispatch `release.yml` with `chart_version: X.Y.Z` and `server_tag: <server RELEASE tag>` (or matching `appVersion`). Never release a version where the tag commit's `Chart.yaml` disagrees with the release version, and never move an existing tag to "fix" `Chart.yaml` — bump a new version instead.
4. Watch `release.yml` to `completed`/`success` (`Ensure release tag` -> `Validate chart` -> `Lint chart` -> `Render chart` -> `Reject existing chart version` -> `Package and push` -> `Verify published chart`). If it fails after creating the git tag, **do not delete or reuse that tag**; fix on `main`, bump to the next free SemVer (passing all three pre-flight checks again), and release with the new version.
5. Verify online: GitHub release `title == vX.Y.Z`, non-draft, non-prerelease, `releases/latest` is `vX.Y.Z` (or expected latest), and pull `oci://ghcr.io/openstor/charts/openstor:<X.Y.Z>` into a temp dir (with temporary `DOCKER_CONFIG` and `HELM_CONFIG_HOME`/`HELM_CACHE_HOME`/`HELM_DATA_HOME` cleaned afterward) to confirm `Chart.yaml` `version` and `appVersion` inside the pulled `.tgz` match exactly. Previous version/tag numbers from failed or accidental attempts (`1.0.0`, `1.0.1`) must never be reused even after owner-authorized cleanup of unpublished orphan refs; published release tags are immutable and must never be moved or deleted.

All images and OCI references must use the explicit `ghcr.io/openstor/...` host (for example `ghcr.io/openstor/openstor:<tag>` and `oci://ghcr.io/openstor/charts/openstor`). Never use hostless Docker Hub-style references or publish to Docker Hub.
