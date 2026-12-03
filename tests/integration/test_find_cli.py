import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT


class TestNameLookupProcess(unittest.TestCase):
    def test_cli_batch_and_stdin_are_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / "contacts.json"
            registry.write_text(
                json.dumps(
                    [
                        {
                            "name": "Jose Example",
                            "linkedin_url": "https://www.linkedin.com/in/jose-example/",
                            "role": "hr",
                            "resume": "bn",
                            "added_at": "2026-12-01T00:00:00Z",
                            "sent_at": None,
                        }
                    ]
                )
            )
            before = registry.read_bytes()
            prefix = [
                sys.executable,
                str(ROOT / "contacts.py"),
                "--registry",
                str(registry),
                "find",
            ]
            for argv, data in [
                (["Jose Example", "Alice Sample"], None),
                (["--names", "Jose Example", "Alice Sample"], None),
                (["--names", "Jose Example,Alice Sample"], None),
                (["Jose Example, Alice Sample"], None),
                (['["Jose Example", "Alice Sample"]'], None),
                (["--names", "Jose Example", "--names", "Alice Sample"], None),
                (["--names-file", "-"], json.dumps(["Jose Example", "Alice Sample"])),
            ]:
                response = subprocess.run(
                    prefix + argv, input=data, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(response.returncode, 0, response.stderr)
                payload = json.loads(response.stdout)
                self.assertEqual(payload["code"], "name_matches_ready")
                self.assertEqual(payload["data"]["not_found_names"], ["Alice Sample"])
                self.assertEqual(payload["data"]["results"][0]["matches"][0]["resume"], "bn")
                self.assertEqual(registry.read_bytes(), before)
