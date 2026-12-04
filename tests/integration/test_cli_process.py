from tests.helpers import CONTACT_URL as URL
from tests.helpers import RegistryTestCase


class TestCliProcess(RegistryTestCase):
    subprocess_cli = True

    def test_help_and_invalid_inputs(self):
        self.assertIn("Offline workflow", self.run_cli("help").stdout)
        self.assertIn("--text", self.run_cli("help", "message").stdout)
        self.assertIn("--registry", self.run_cli("--help").stdout)
        for url in (
            "https://example.com/in/alex",
            "https://www.linkedin.com/company/alex",
            "https://linkedin.com/in/a/b",
        ):
            self.run_cli("get", "--url", url, code=1)
        self.run_cli("get", "--url", URL, code=1)
        self.run_cli("add", "--url", URL, "--name", " ", "--role", "hr", "--resume", "bn", code=1)
        self.run_cli("list", "--role", "unknown", code=2)
        self.add_contact()
        before = self.registry.read_bytes()
        self.run_cli("update", "--url", URL, code=1)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_real_json_envelope_and_stderr_exit_codes(self):
        import json

        success = self.run_cli("list")
        self.assertEqual(json.loads(success.stdout)["data"], [])
        self.assertEqual(success.stderr, "")
        missing = self.run_cli("get", URL, code=1)
        self.assertEqual(missing.stdout, "")
        self.assertEqual(missing.envelope["code"], "contact_not_found")
        invalid = self.run_cli("message", URL, "--mark", code=2)
        self.assertEqual(invalid.stdout, "")
        self.assertEqual(invalid.envelope["code"], "invalid_arguments")
        self.assertEqual(self.registry.read_text(encoding="utf-8"), "[]\n")

    def test_real_short_text_and_rewrite_do_not_repeat_send(self):
        import json

        from tests.helpers import make_contact

        row = make_contact(
            name="Example",
            url=URL,
            role="developer",
            resume="ai",
            review_status="approved",
            review_batch_id="reviewed",
            review={
                "reviewer": "agent",
                "reason": "Reviewed profile",
                "at": "2026-01-01T00:00:00Z",
            },
        )
        self.registry.write_text(json.dumps([row]), encoding="utf-8")
        result = self.run_cli("message", URL, "--short", "--mark-sent")
        self.assertTrue(result.data["send_recorded"])
        original = self.registry.read_bytes()
        rewrite = self.run_cli("message", URL, "--short", "--rewrite", "--text")
        self.assertTrue(rewrite.stdout.startswith("Hi Example,"))
        self.assertLessEqual(len(rewrite.stdout.strip()), 300)
        self.assertIsNone(rewrite.envelope)
        self.assertEqual(rewrite.stderr, "")
        self.assertEqual(self.registry.read_bytes(), original)

    def test_root_entry_point_and_generated_handoff_from_another_directory(self):
        import json
        import subprocess
        import sys

        from tests.helpers import ROOT, make_contact

        package = self.root / "review-package"
        rows = [
            make_contact(name="Example %s" % i, url="https://www.linkedin.com/in/batch-%s/" % i)
            for i in range(10)
        ]
        self.registry.write_text(json.dumps(rows), encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "contacts.py"),
                "--registry",
                str(self.registry),
                "review-batch",
                "--export",
                str(package),
            ],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)["data"]
        self.assertEqual(data["handoff_argv"][1], str(ROOT / "contacts.py"))
        handoff = subprocess.run(
            data["handoff_argv"],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(handoff.returncode, 0, handoff.stderr)
        self.assertIn("Example 0", handoff.stdout)
