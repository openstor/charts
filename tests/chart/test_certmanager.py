import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "charts" / "openstor"
AUTH = ["--set", "auth.existingSecret=openstor-root"]


def helm_template(*args, check=True):
    command = ["helm", "template", "test", str(CHART), *AUTH, *args]
    result = subprocess.run(command, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise AssertionError(
            f"helm template failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result


def render(*args):
    result = helm_template(*args)
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def find_resource(resources, kind, name):
    matches = [
        resource
        for resource in resources
        if resource.get("kind") == kind
        and resource.get("metadata", {}).get("name") == name
    ]
    if len(matches) != 1:
        names = [
            f"{r.get('kind')}/{r.get('metadata', {}).get('name')}" for r in resources
        ]
        raise AssertionError(f"expected one {kind}/{name}, found {matches!r} in {names!r}")
    return matches[0]


def statefulset(resources):
    return find_resource(resources, "StatefulSet", "test-openstor")


def container(resources):
    return statefulset(resources)["spec"]["template"]["spec"]["containers"][0]


def volume(resources, name):
    volumes = statefulset(resources)["spec"]["template"]["spec"]["volumes"]
    matches = [item for item in volumes if item["name"] == name]
    if len(matches) != 1:
        raise AssertionError(f"expected one volume {name}, found {matches!r}")
    return matches[0]


def cert_manager_resources(resources):
    return [
        resource
        for resource in resources
        if str(resource.get("apiVersion", "")).startswith("cert-manager.io/")
    ]


class DefaultAndExistingSecretTest(unittest.TestCase):
    def test_default_render_has_no_cert_manager_or_tls_changes(self):
        resources = render()
        self.assertEqual(cert_manager_resources(resources), [])
        args = container(resources)["args"]
        self.assertNotIn("--certs-dir", args)
        volumes = statefulset(resources)["spec"]["template"]["spec"].get("volumes", [])
        storage = {item["name"]: item for item in volumes}
        self.assertNotIn("certs", storage)
        self.assertNotIn("certs-ca", storage)

    def test_existing_secret_still_mounts_public_crt_and_private_key(self):
        resources = render(
            "--set",
            "tls.enabled=true",
            "--set",
            "tls.existingSecret=openstor-tls",
        )
        self.assertEqual(cert_manager_resources(resources), [])
        self.assertIn("--certs-dir", container(resources)["args"])
        certs = volume(resources, "certs")
        self.assertEqual(certs["secret"]["secretName"], "openstor-tls")
        self.assertNotIn("items", certs["secret"])
        self.assertEqual(volume(resources, "certs-ca"), {"name": "certs-ca", "emptyDir": {}})

    def test_existing_secret_missing_fails_closed(self):
        result = helm_template("--set", "tls.enabled=true", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tls.existingSecret is required", result.stderr + result.stdout)


class SelfSignedTest(unittest.TestCase):
    def test_self_signed_renders_issuer_ca_certificate_and_key_mapping(self):
        resources = render(
            "--set",
            "tls.enabled=true",
            "--set",
            "tls.certManager.enabled=true",
            "--set",
            "tls.certManager.mode=selfSigned",
            "--set-json",
            'tls.certManager.certificate.dnsNames=["openstor-0.openstor-headless.openstor.svc.cluster.local","openstor.openstor.svc.cluster.local"]',
        )
        cm = cert_manager_resources(resources)
        self.assertEqual(len(cm), 4)

        self._verify_self_signed(resources)

    def _verify_self_signed(self, resources):
        selfSigned = find_resource(resources, "Issuer", "test-openstor-selfsigned")
        self.assertEqual(selfSigned["apiVersion"], "cert-manager.io/v1")
        self.assertEqual(selfSigned["spec"], {"selfSigned": {}})

        ca_cert = find_resource(resources, "Certificate", "test-openstor-ca")
        self.assertTrue(ca_cert["spec"]["isCA"])
        self.assertEqual(ca_cert["spec"]["secretName"], "test-openstor-ca")
        self.assertEqual(ca_cert["spec"]["issuerRef"]["name"], "test-openstor-selfsigned")

        ca_issuer = find_resource(resources, "Issuer", "test-openstor-ca")
        self.assertEqual(ca_issuer["spec"], {"ca": {"secretName": "test-openstor-ca"}})

        leaf = find_resource(resources, "Certificate", "test-openstor-tls")
        self.assertEqual(leaf["spec"]["secretName"], "test-openstor-tls")
        self.assertEqual(
            leaf["spec"]["dnsNames"],
            [
                "openstor-0.openstor-headless.openstor.svc.cluster.local",
                "openstor.openstor.svc.cluster.local",
            ],
        )
        self.assertEqual(leaf["spec"]["issuerRef"], {"name": "test-openstor-ca", "kind": "Issuer", "group": "cert-manager.io"})

        args = container(resources)["args"]
        self.assertIn("--certs-dir", args)
        self.assertIn("/etc/openstor/certs", args)

        certs = volume(resources, "certs")
        self.assertEqual(certs["secret"]["secretName"], "test-openstor-tls")
        self.assertEqual(
            certs["secret"]["items"],
            [
                {"key": "tls.crt", "path": "public.crt"},
                {"key": "tls.key", "path": "private.key"},
            ],
        )
        ca_volume = volume(resources, "certs-ca")
        self.assertEqual(ca_volume["secret"]["secretName"], "test-openstor-tls")
        self.assertTrue(ca_volume["secret"]["optional"])
        self.assertEqual(
            ca_volume["secret"]["items"],
            [{"key": "ca.crt", "path": "ca.crt"}],
        )
        mounts = {
            item["name"]: item["mountPath"]
            for item in container(resources)["volumeMounts"]
        }
        self.assertEqual(mounts["certs"], "/etc/openstor/certs")
        self.assertEqual(mounts["certs-ca"], "/etc/openstor/certs/CAs")

        probes = container(resources)
        for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
            self.assertEqual(probes[probe]["httpGet"]["scheme"], "HTTPS")


class AcmeTest(unittest.TestCase):
    def test_acme_renders_issuer_certificate_and_solvers(self):
        resources = render(
            "--set",
            "tls.enabled=true",
            "--set",
            "tls.certManager.enabled=true",
            "--set",
            "tls.certManager.mode=acme",
            "--set",
            "tls.certManager.acme.email=ops@example.com",
            "--set",
            "tls.certManager.acme.server=https://acme-staging-v02.api.letsencrypt.org/directory",
            "--set-json",
            'tls.certManager.acme.solvers=[{"dns01":{"cloudDNS":{"project":"my-project","serviceAccountSecretRef":{"name":"clouddns","key":"sa.json"}}}}]',
            "--set-json",
            'tls.certManager.certificate.dnsNames=["s3.example.com","*.s3.example.com"]',
        )
        cm = cert_manager_resources(resources)
        self.assertEqual(len(cm), 2)

        issuer = find_resource(resources, "Issuer", "test-openstor-acme")
        self.assertEqual(
            issuer["spec"]["acme"],
            {
                "email": "ops@example.com",
                "server": "https://acme-staging-v02.api.letsencrypt.org/directory",
                "privateKeySecretRef": {"name": "test-openstor-acme-account-key"},
                "solvers": [
                    {
                        "dns01": {
                            "cloudDNS": {
                                "project": "my-project",
                                "serviceAccountSecretRef": {
                                    "name": "clouddns",
                                    "key": "sa.json",
                                },
                            }
                        }
                    }
                ],
            },
        )

        leaf = find_resource(resources, "Certificate", "test-openstor-tls")
        self.assertEqual(
            leaf["spec"]["dnsNames"],
            ["s3.example.com", "*.s3.example.com"],
        )
        self.assertEqual(
            leaf["spec"]["issuerRef"],
            {"name": "test-openstor-acme", "kind": "Issuer", "group": "cert-manager.io"},
        )
        self.assertEqual(
            volume(resources, "certs")["secret"]["items"],
            [
                {"key": "tls.crt", "path": "public.crt"},
                {"key": "tls.key", "path": "private.key"},
            ],
        )

    def test_external_cluster_issuer_reference_creates_only_certificate(self):
        resources = render(
            "--set",
            "tls.enabled=true",
            "--set",
            "tls.certManager.enabled=true",
            "--set",
            "tls.certManager.mode=acme",
            "--set",
            "tls.certManager.issuerRef.name=letsencrypt-prod",
            "--set",
            "tls.certManager.issuerRef.kind=ClusterIssuer",
            "--set-json",
            'tls.certManager.certificate.dnsNames=["pod-0.openstor-headless.openstor.svc.cluster.local"]',
        )
        cm = cert_manager_resources(resources)
        self.assertEqual([resource["kind"] for resource in cm], ["Certificate"])
        leaf = cm[0]
        self.assertEqual(
            leaf["spec"]["issuerRef"],
            {"name": "letsencrypt-prod", "kind": "ClusterIssuer", "group": "cert-manager.io"},
        )

    def test_external_self_signed_issuer_reference_allows_custom_secret_names(self):
        resources = render(
            "--set",
            "tls.enabled=true",
            "--set",
            "tls.certManager.enabled=true",
            "--set",
            "tls.certManager.mode=selfSigned",
            "--set",
            "tls.certManager.issuerRef.name=my-ca-issuer",
            "--set",
            "tls.certManager.certificate.name=openstor-cert",
            "--set",
            "tls.certManager.certificate.secretName=openstor-custom-tls",
            "--set",
            "tls.certManager.certificate.secretTemplate.annotations.example\\.com/team=storage",
            "--set-json",
            'tls.certManager.certificate.dnsNames=["*.openstor-headless.openstor.svc.cluster.local"]',
        )
        cm = cert_manager_resources(resources)
        self.assertEqual([resource["kind"] for resource in cm], ["Certificate"])
        leaf = cm[0]
        self.assertEqual(leaf["metadata"]["name"], "openstor-cert")
        self.assertEqual(leaf["spec"]["secretName"], "openstor-custom-tls")
        self.assertEqual(
            leaf["spec"]["secretTemplate"],
            {"annotations": {"example.com/team": "storage"}},
        )
        self.assertEqual(volume(resources, "certs")["secret"]["secretName"], "openstor-custom-tls")
        self.assertEqual(volume(resources, "certs-ca")["secret"]["secretName"], "openstor-custom-tls")


class NegativeValidationTest(unittest.TestCase):
    def assert_render_fails(self, args, message):
        result = helm_template(*args, check=False)
        self.assertNotEqual(result.returncode, 0, f"expected failure for {args}")
        self.assertIn(message, result.stderr + result.stdout)

    def test_cert_manager_requires_tls_enabled(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.certManager.enabled=true",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["openstor.example.com"]',
            ],
            "tls.certManager.enabled requires tls.enabled=true",
        )

    def test_existing_secret_and_cert_manager_conflict(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.existingSecret=openstor-tls",
                "--set",
                "tls.certManager.enabled=true",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["openstor.example.com"]',
            ],
            "tls.existingSecret and tls.certManager.enabled are mutually exclusive",
        )

    def test_invalid_mode(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=not-a-mode",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["openstor.example.com"]',
            ],
            "tls.certManager.mode must be selfSigned or acme",
        )

    def test_self_signed_requires_dns_names(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=selfSigned",
            ],
            "tls.certManager.certificate.dnsNames must contain at least one DNS name",
        )

    def test_acme_requires_dns_names(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=acme",
                "--set",
                "tls.certManager.acme.email=ops@example.com",
            ],
            "tls.certManager.certificate.dnsNames must contain at least one DNS name",
        )

    def test_acme_issuer_requires_email(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=acme",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["s3.example.com"]',
            ],
            "tls.certManager.acme.email is required",
        )

    def test_acme_create_issuer_disabled_requires_issuer_ref(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=acme",
                "--set",
                "tls.certManager.acme.createIssuer=false",
                "--set",
                "tls.certManager.acme.email=ops@example.com",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["s3.example.com"]',
            ],
            "tls.certManager.issuerRef.name is required when tls.certManager.acme.createIssuer is false",
        )

    def test_self_signed_create_issuer_disabled_requires_issuer_ref(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=selfSigned",
                "--set",
                "tls.certManager.selfSigned.createIssuer=false",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["openstor.example.com"]',
            ],
            "tls.certManager.issuerRef.name is required when tls.certManager.selfSigned.createIssuer is false",
        )

    def test_invalid_issuer_ref_kind(self):
        self.assert_render_fails(
            [
                "--set",
                "tls.enabled=true",
                "--set",
                "tls.certManager.enabled=true",
                "--set",
                "tls.certManager.mode=acme",
                "--set",
                "tls.certManager.issuerRef.name=my-issuer",
                "--set",
                "tls.certManager.issuerRef.kind=UnknownKind",
                "--set-json",
                'tls.certManager.certificate.dnsNames=["s3.example.com"]',
            ],
            "tls.certManager.issuerRef.kind must be Issuer or ClusterIssuer",
        )


if __name__ == "__main__":
    unittest.main()
