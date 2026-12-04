import io
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from career_agent import contacts
from tests.helpers import RegistryTestCase


class TestJSONInputs(RegistryTestCase):
    def test_json_stdin_in_additional_sources(self):
        with patch.object(sys, "stdin", io.StringIO('{"name":"Example"}')):
            args = self.parser.parse_args(
                [
                    "add",
                    "linkedin.com/in/a",
                    "--name",
                    "A",
                    "--role",
                    "hr",
                    "--resume",
                    "bn",
                    "--company-file",
                    "-",
                ]
            )
            self.assertEqual(contacts.company_input(args), {"name": "Example"})
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / "contacts.json"
            registry.write_text("[]")
            args = self.parser.parse_args(["priority", "--registry", str(registry), "--apply", "-"])
            payload = {"reviewer": "agent", "priorities": []}
            with (
                patch.object(sys, "stdin", io.StringIO(json.dumps(payload))),
                patch.object(contacts.priorities, "apply_priorities", return_value={}) as apply,
            ):
                contacts.execute(args)
            self.assertEqual(apply.call_args.args[1], payload)
        with patch.object(sys, "stdin", io.StringIO("{broken")):
            with self.assertRaisesRegex(ValueError, "--review-file: invalid JSON at line"):
                contacts.read_json_source("-", "--review-file")
