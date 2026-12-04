"""Flexible spelling, explicit actions: parser and temporary-registry checks."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from career_agent import contacts


class TestCLIInputsProcess(unittest.TestCase):
    def test_find_errors_are_structured_and_do_not_mutate_registry(self):
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / "contacts.json"
            registry.write_text("[]")
            before = registry.read_bytes()
            for names in [
                [],
                ["[invalid]"],
                ["--names", "One,,Two"],
                ["--names", "One", "--names-file", "-"],
            ]:
                result = subprocess.run(
                    [
                        sys.executable,
                        str(contacts.BASE / "contacts.py"),
                        "--registry",
                        str(registry),
                        "find",
                    ]
                    + names,
                    input="[]",
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(json.loads(result.stderr)["ok"])
                self.assertEqual(registry.read_bytes(), before)
