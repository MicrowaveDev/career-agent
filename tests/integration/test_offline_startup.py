"""Clean-checkout imports, removed browser surfaces, and local-only state."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from career_agent import contacts
from tests.fixtures.html import PROFILE_HTML as FIXTURE
from tests.fixtures.html import PROFILE_URL as URL


class OfflineStartup(unittest.TestCase):
    def test_missing_registry_is_created_only_by_successful_html_import(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            registry = root / "new-data" / "contacts.json"
            html = root / "person.html"
            parser, _ = contacts.build_parser()

            def args(*flags):
                return parser.parse_args(["--registry", str(registry), *flags])

            self.assertEqual(contacts.execute(args("list")), [])
            self.assertFalse(registry.exists())
            html.write_text("<html><title>Login</title><body>Sign in</body></html>")
            with self.assertRaises((ValueError, contacts.WorkflowError)):
                contacts.execute(
                    args("collect", str(html), "--role", "developer", "--resume", "fr")
                )
            self.assertFalse(registry.exists())
            html.write_text(FIXTURE)
            result = contacts.execute(
                args("collect", str(html), "--role", "developer", "--resume", "fr")
            )
            self.assertTrue(result["created"])
            self.assertEqual(len(json.loads(registry.read_text())), 1)
            self.assertEqual(json.loads(registry.read_text())[0]["linkedin_url"], URL)

    def test_removed_browser_commands_and_flags_are_not_registered(self):
        parser, _ = contacts.build_parser()
        for argv in [
            ("browser-tab",),
            ("browser-prefetch",),
            ("search-candidates",),
            ("search-select",),
            ("profile", "--active-tab"),
            ("profile", "--tab-id", "1"),
            ("profile", "--script"),
            ("profile", "--prepare"),
            ("save-profiles", "--manifest", "x", "--decisions", "y", "--close"),
        ]:
            with (
                self.subTest(argv=argv),
                redirect_stderr(io.StringIO()),
                patch.object(contacts, "read_registry") as read,
            ):
                with self.assertRaises(SystemExit) as error:
                    parser.parse_args(argv)
                self.assertEqual(error.exception.code, 2)
                read.assert_not_called()
        for name in (
            "chrome_rpc",
            "chrome_evaluate",
            "browser_tab",
            "browser_prefetch",
            "profile_javascript",
        ):
            self.assertFalse(hasattr(contacts, name))
