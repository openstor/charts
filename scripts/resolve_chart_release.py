#!/usr/bin/env python3
"""Resolve and validate chart release metadata for release.yml.

Reads GITHUB_EVENT_NAME, GITHUB_REF_NAME, INPUT_CHART_VERSION, INPUT_SERVER_TAG
and GH_TOKEN from the environment, writes chart_version, chart_tag and
server_tag to GITHUB_OUTPUT when set, and prints them otherwise.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request

CHART_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
CHART_TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+)$")
SERVER_TAG_RE = re.compile(r"^RELEASE\.\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z$")
SERVER_REPO = "openstor/openstor"


def chart_version_from_env(env):
    event = env.get("GITHUB_EVENT_NAME", "")
    if event == "workflow_dispatch":
        version = env.get("INPUT_CHART_VERSION", "").strip()
        if not CHART_VERSION_RE.match(version):
            raise ValueError(
                f"chart_version {version!r} must be strict SemVer MAJOR.MINOR.PATCH without a leading v"
            )
        return version
    if event == "push":
        ref = env.get("GITHUB_REF_NAME", "") or env.get("GITHUB_REF", "")
        if ref.startswith("refs/tags/"):
            ref = ref[len("refs/tags/") :]
        match = CHART_TAG_RE.match(ref)
        if not match:
            raise ValueError(
                f"release tag {ref!r} must be vMAJOR.MINOR.PATCH (for example v0.2.0)"
            )
        return match.group(1)
    raise ValueError(f"unsupported event {event!r}; expected push tag or workflow_dispatch")


def validate_server_tag(tag):
    if not SERVER_TAG_RE.match(tag or ""):
        raise ValueError(
            f"server_tag {tag!r} must be an OpenStor release tag (RELEASE.YYYY-MM-DDTHH-MM-SSZ)"
        )
    return tag


def github_get(path, token, fetch=None):
    if fetch is not None:
        return fetch(path)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "openstor-charts-release",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"https://api.github.com{path}",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"GitHub API {path} returned HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub API {path} failed: {exc}") from exc


def release_is_published_stable(release, expected_tag=None):
    if not isinstance(release, dict):
        return False
    tag = release.get("tag_name", "")
    if release.get("draft") or release.get("prerelease"):
        return False
    if not SERVER_TAG_RE.match(tag):
        return False
    if expected_tag is not None and tag != expected_tag:
        return False
    return True


def resolve_server_tag(explicit, token, fetch=None):
    fetch = fetch or (lambda path: github_get(path, token))
    if explicit and explicit.strip():
        tag = validate_server_tag(explicit.strip())
        release = fetch(f"/repos/{SERVER_REPO}/releases/tags/{tag}")
        if release is None:
            raise RuntimeError(f"OpenStor release {tag} was not found")
        if not release_is_published_stable(release, expected_tag=tag):
            raise RuntimeError(
                f"OpenStor release {tag} is not a published stable release (draft or prerelease)"
            )
        return tag

    release = fetch(f"/repos/{SERVER_REPO}/releases/latest")
    if release is None:
        raise RuntimeError(
            "no published stable OpenStor release found; publish a server release "
            "or pass the workflow_dispatch server_tag input"
        )
    if not release_is_published_stable(release):
        raise RuntimeError(
            "latest OpenStor release is not a published stable RELEASE.* release"
        )
    return release["tag_name"]


def resolve(env, fetch=None):
    version = chart_version_from_env(env)
    server_tag = resolve_server_tag(env.get("INPUT_SERVER_TAG", ""), env.get("GH_TOKEN", ""), fetch=fetch)
    return {
        "chart_version": version,
        "chart_tag": f"v{version}",
        "server_tag": server_tag,
    }


def main():
    try:
        metadata = resolve(os.environ)
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    lines = [f"{key}={value}" for key, value in metadata.items()]
    output_path = os.environ.get("GITHUB_OUTPUT", "")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
