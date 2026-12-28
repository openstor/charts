import unittest

from resolve_chart_release import resolve, resolve_server_tag


class ResolveChartReleaseTest(unittest.TestCase):
    def test_push_tag(self):
        meta = resolve(
            {
                "GITHUB_EVENT_NAME": "push",
                "GITHUB_REF_NAME": "v0.2.0",
                "GH_TOKEN": "token",
            },
            fetch=lambda path: {"tag_name": "RELEASE.2026-12-15T19-14-38Z", "draft": False, "prerelease": False},
        )
        self.assertEqual(
            meta,
            {
                "chart_version": "0.2.0",
                "chart_tag": "v0.2.0",
                "server_tag": "RELEASE.2026-12-15T19-14-38Z",
            },
        )

    def test_dispatch_version_must_be_strict_semver(self):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "INPUT_CHART_VERSION": "v0.2.0"}
        with self.assertRaises(ValueError):
            resolve(env, fetch=lambda path: None)

    def test_explicit_server_tag(self):
        tag = "RELEASE.2026-12-15T19-14-38Z"
        seen = []

        def fetch(path):
            seen.append(path)
            return {"tag_name": tag, "draft": False, "prerelease": False}

        self.assertEqual(resolve_server_tag(tag, "token", fetch=fetch), tag)
        self.assertEqual(seen, [f"/repos/openstor/openstor/releases/tags/{tag}"])

    def test_explicit_server_tag_rejects_draft_or_prerelease(self):
        tag = "RELEASE.2026-12-15T19-14-38Z"
        for release in (
            {"tag_name": tag, "draft": True, "prerelease": False},
            {"tag_name": tag, "draft": False, "prerelease": True},
        ):
            with self.assertRaises(RuntimeError):
                resolve_server_tag(tag, "token", fetch=lambda path, release=release: release)

    def test_latest_missing_release_fails_closed(self):
        with self.assertRaises(RuntimeError):
            resolve_server_tag("", "token", fetch=lambda path: None)


if __name__ == "__main__":
    unittest.main()
