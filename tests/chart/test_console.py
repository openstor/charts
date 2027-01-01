import unittest

from test_certmanager import (
    container,
    find_resource,
    helm_template,
    render,
    statefulset,
)


def resources_of_kind(resources, kind):
    return [resource for resource in resources if resource.get("kind") == kind]


def environment(resources):
    return {
        item["name"]: item.get("value")
        for item in container(resources).get("env", [])
        if "value" in item
    }


class ConsoleTest(unittest.TestCase):
    def test_tls_console_uses_server_container_and_pod_zero_service(self):
        resources = render(
            "--set", "server.replicas=1",
            "--set", "persistence.enabled=false",
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set", "tls.enabled=true",
            "--set", "tls.existingSecret=openstor-tls",
        )

        env = environment(resources)
        self.assertEqual(env["OPENSTOR_CONSOLE_PUBLIC_URL"], "https://console.example.com")
        self.assertEqual(env["OPENSTOR_CONSOLE_S3_PUBLIC_URL"], "https://s3.example.com")
        args = container(resources)["args"]
        self.assertIn("--console-address", args)
        self.assertEqual(args[args.index("--console-address") + 1], ":9001")
        self.assertIn("--console-certs-dir", args)
        self.assertEqual(
            args[args.index("--console-certs-dir") + 1], "/etc/openstor/certs"
        )
        ports = container(resources)["ports"]
        self.assertIn(
            {"name": "console", "containerPort": 9001, "protocol": "TCP"}, ports
        )

        service = find_resource(resources, "Service", "test-openstor-console")
        self.assertEqual(service["spec"]["type"], "ClusterIP")
        self.assertEqual(
            service["spec"]["selector"]["statefulset.kubernetes.io/pod-name"],
            "test-openstor-0",
        )
        self.assertEqual(
            service["spec"]["ports"],
            [{"name": "console", "port": 9001, "targetPort": "console", "protocol": "TCP"}],
        )
        self.assertEqual(resources_of_kind(resources, "Ingress"), [])

    def test_distributed_console_proxy_settings_do_not_share_s3_service(self):
        resources = render(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8","fd00::/8"]',
        )

        args = container(resources)["args"]
        self.assertIn("--console-address", args)
        self.assertEqual(args[args.index("--console-address") + 1], ":9001")
        self.assertNotIn("--console-certs-dir", args)
        env = environment(resources)
        self.assertEqual(env["OPENSTOR_CONSOLE_PUBLIC_URL"], "https://console.example.com")
        self.assertEqual(env["OPENSTOR_CONSOLE_S3_PUBLIC_URL"], "https://s3.example.com")
        self.assertEqual(env["OPENSTOR_CONSOLE_TRUSTED_PROXIES"], "10.0.0.0/8,fd00::/8")

        service = find_resource(resources, "Service", "test-openstor-console")
        self.assertEqual(
            service["spec"]["selector"]["statefulset.kubernetes.io/pod-name"],
            "test-openstor-0",
        )
        self.assertNotIn("sessionAffinity", service["spec"])
        s3_service = find_resource(resources, "Service", "test-openstor")
        self.assertEqual([port["name"] for port in s3_service["spec"]["ports"]], ["s3"])
        self.assertEqual(statefulset(resources)["spec"]["replicas"], 4)

    def test_console_service_and_ingress_are_configurable(self):
        resources = render(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            "--set", "console.service.type=LoadBalancer",
            "--set", "console.service.port=9443",
            "--set", "console.service.annotations.service\\.beta\\.kubernetes\\.io/example=console",
            "--set", "console.ingress.enabled=true",
            "--set", "console.ingress.className=nginx",
            "--set", "console.ingress.annotations.nginx\\.ingress\\.kubernetes\\.io/proxy-body-size=0",
            "--set-json", 'console.ingress.hosts=[{"host":"console.example.com","paths":[{"path":"/","pathType":"Prefix"}]}]',
            "--set-json", 'console.ingress.tls=[{"secretName":"console-public-tls","hosts":["console.example.com"]}]',
        )

        service = find_resource(resources, "Service", "test-openstor-console")
        self.assertEqual(service["spec"]["type"], "LoadBalancer")
        self.assertEqual(service["spec"]["ports"][0]["port"], 9443)
        self.assertEqual(
            service["metadata"]["annotations"],
            {"service.beta.kubernetes.io/example": "console"},
        )

        ingress = find_resource(resources, "Ingress", "test-openstor-console")
        self.assertEqual(ingress["spec"]["ingressClassName"], "nginx")
        self.assertEqual(
            ingress["metadata"]["annotations"],
            {"nginx.ingress.kubernetes.io/proxy-body-size": "0"},
        )
        rule = ingress["spec"]["rules"][0]
        self.assertEqual(rule["host"], "console.example.com")
        path = rule["http"]["paths"][0]
        self.assertEqual(path["path"], "/")
        self.assertEqual(path["pathType"], "Prefix")
        self.assertEqual(
            path["backend"]["service"],
            {"name": "test-openstor-console", "port": {"name": "console"}},
        )
        self.assertEqual(
            ingress["spec"]["tls"],
            [{"secretName": "console-public-tls", "hosts": ["console.example.com"]}],
        )

    def test_console_resource_names_stay_within_kubernetes_dns_limit(self):
        fullname = "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyzabcdefgh"
        console_name = "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyzabcdefgh-co"
        resources = render(
            "--set", f"fullnameOverride={fullname}",
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            "--set", "console.ingress.enabled=true",
            "--set-json", 'console.ingress.hosts=[{"host":"console.example.com","paths":[{"path":"/","pathType":"Prefix"}]}]',
        )

        service = find_resource(resources, "Service", console_name)
        self.assertEqual(len(service["metadata"]["name"]), 63)
        self.assertEqual(
            service["spec"]["selector"]["statefulset.kubernetes.io/pod-name"],
            fullname + "-0",
        )
        ingress = find_resource(resources, "Ingress", console_name)
        backend = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
        self.assertEqual(backend["name"], console_name)

    def test_console_requires_stable_browser_origins_with_direct_tls(self):
        for origins, missing in (
            (["--set", "console.s3PublicURL=https://s3.example.com"], "console.publicURL is required when console.enabled=true"),
            (["--set", "console.publicURL=https://console.example.com"], "console.s3PublicURL is required when console.enabled=true"),
        ):
            with self.subTest(missing=missing):
                result = helm_template(
                    "--set", "console.enabled=true",
                    "--set", "tls.enabled=true",
                    "--set", "tls.existingSecret=openstor-tls",
                    *origins,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(missing, result.stderr + result.stdout)

    def test_cleartext_console_requires_trusted_proxies_and_public_url(self):
        result = helm_template(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "console.trustedProxies and console.publicURL are required",
            result.stderr + result.stdout,
        )

    def test_trusted_proxies_always_require_public_url(self):
        result = helm_template(
            "--set", "console.enabled=true",
            "--set", "tls.enabled=true",
            "--set", "tls.existingSecret=openstor-tls",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("console.publicURL is required", result.stderr + result.stdout)

    def test_proxy_public_url_must_be_https(self):
        result = helm_template(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=http://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("console.publicURL must use https://", result.stderr + result.stdout)

    def test_s3_public_url_must_be_https(self):
        for extra_args in (
            ["--set", "tls.enabled=true", "--set", "tls.existingSecret=openstor-tls"],
            ["--set-json", 'console.trustedProxies=["10.0.0.0/8"]'],
        ):
            with self.subTest(extra_args=extra_args):
                result = helm_template(
                    "--set", "console.enabled=true",
                    "--set", "console.publicURL=https://console.example.com",
                    "--set", "console.s3PublicURL=http://s3.example.com",
                    *extra_args,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(
                    "console.s3PublicURL must use https://",
                    result.stderr + result.stdout,
                )

    def test_ingress_path_type_defaults_to_prefix(self):
        resources = render(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            "--set", "console.ingress.enabled=true",
            "--set-json", 'console.ingress.hosts=[{"host":"console.example.com","paths":[{"path":"/"}]}]',
        )
        ingress = find_resource(resources, "Ingress", "test-openstor-console")
        path = ingress["spec"]["rules"][0]["http"]["paths"][0]
        self.assertEqual(path["pathType"], "Prefix")

    def test_ingress_requires_console_listener(self):
        result = helm_template("--set", "console.ingress.enabled=true", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("console.ingress.enabled requires console.enabled=true", result.stderr + result.stdout)

    def test_ingress_requires_a_host_and_path(self):
        for hosts in (
            "[]",
            '[{"host":"console.example.com","paths":[]}]',
            '[{"host":"","paths":[{"path":"/","pathType":"Prefix"}]}]',
            '[{"host":"console.example.com","paths":[{"path":"","pathType":"Prefix"}]}]',
        ):
            with self.subTest(hosts=hosts):
                result = helm_template(
                    "--set", "console.enabled=true",
                    "--set", "console.publicURL=https://console.example.com",
                    "--set", "console.s3PublicURL=https://s3.example.com",
                    "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
                    "--set", "console.ingress.enabled=true",
                    "--set-json", "console.ingress.hosts=" + hosts,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(
                    "console.ingress.hosts must contain a non-empty host with at least one non-empty path",
                    result.stderr + result.stdout,
                )

    def test_console_port_must_differ_from_s3_port(self):
        result = helm_template(
            "--set", "console.enabled=true",
            "--set", "console.port=9000",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("console.port must differ from server.port", result.stderr + result.stdout)


    def test_default_render_has_no_console_listener_or_legacy_admin_flags(self):
        resources = render()
        args = container(resources)["args"]
        self.assertNotIn("--console-address", args)
        self.assertNotIn("--console-certs-dir", args)
        self.assertNotIn("--admin-address", args)
        self.assertNotIn("--admin-certs-dir", args)
        self.assertEqual(
            sorted(
                resource["metadata"]["name"]
                for resource in resources_of_kind(resources, "Service")
            ),
            ["test-openstor", "test-openstor-headless"],
        )
        self.assertEqual(resources_of_kind(resources, "Ingress"), [])

    def test_console_session_settings_render_as_environment(self):
        resources = render(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com",
            "--set", "console.s3PublicURL=https://s3.example.com",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            "--set", "console.sessionDuration=1800",
            "--set", "console.maxSessionsPerParent=32",
        )
        env = environment(resources)
        self.assertEqual(env["OPENSTOR_CONSOLE_SESSION_DURATION"], "1800")
        self.assertEqual(env["OPENSTOR_IAM_MAX_SESSIONS_PER_PARENT"], "32")

    def test_console_session_settings_fail_closed_out_of_range(self):
        for set_arg, message in (
            (
                "--set=console.sessionDuration=899",
                "console.sessionDuration must be an integer between 900 and 43200 seconds",
            ),
            (
                "--set=console.maxSessionsPerParent=0",
                "console.maxSessionsPerParent must be an integer between 1 and 1024",
            ),
        ):
            with self.subTest(set_arg=set_arg):
                result = helm_template(
                    "--set", "console.enabled=true",
                    "--set", "console.publicURL=https://console.example.com",
                    "--set", "console.s3PublicURL=https://s3.example.com",
                    "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
                    set_arg,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr + result.stdout)

    def test_console_public_urls_must_be_bare_https_origins(self):
        for field in ("console.publicURL", "console.s3PublicURL"):
            for bad in ("https://example.com/storage", "https://example.com?x=1", "https://example.com#frag", "http://example.com"):
                with self.subTest(field=field, bad=bad):
                    result = helm_template(
                        "--set", "console.enabled=true",
                        "--set", "console.publicURL=https://console.example.com",
                        "--set", "console.s3PublicURL=https://s3.example.com",
                        "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
                        "--set", f"{field}={bad}",
                        check=False,
                    )
                    self.assertNotEqual(result.returncode, 0, f"{field}={bad} should fail render")
        # Valid origins with non-default port and trailing root slash still render.
        ok = helm_template(
            "--set", "console.enabled=true",
            "--set", "console.publicURL=https://console.example.com:9445/",
            "--set", "console.s3PublicURL=https://s3.example.com:9443",
            "--set-json", 'console.trustedProxies=["10.0.0.0/8"]',
            check=False,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)


if __name__ == "__main__":
    unittest.main()
