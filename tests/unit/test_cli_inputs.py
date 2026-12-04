"""Flexible spelling, explicit actions: parser and temporary-registry checks."""

import io
import json
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from career_agent import contacts


class CLIInputs(unittest.TestCase):
    def setUp(self):
        self.parser, _ = contacts.build_parser()

    def test_positional_url_aliases_keep_existing_flags(self):
        url = "https://www.linkedin.com/in/example/"
        for command, extra in [
            ("get", []),
            ("message", []),
            ("mark-sent", []),
            ("archive-html", []),
            ("update", ["--resume", "ai"]),
            ("add", ["--name", "Example", "--role", "hr", "--resume", "bn"]),
            (
                "review",
                [
                    "--batch-id",
                    "b",
                    "--decision",
                    "approved",
                    "--reviewer",
                    "agent",
                    "--reason",
                    "Reason",
                ],
            ),
        ]:
            with self.subTest(command=command):
                self.assertEqual(self.parser.parse_args([command, url] + extra).url, url)
                self.assertEqual(self.parser.parse_args([command, "--url", url] + extra).url, url)

    def test_single_file_aliases(self):
        for command, target, filename, extra in [
            ("profile", "html", "profile.html", []),
            ("collect", "html", "profile.html", []),
            ("save-profile", "file", "profile.json", ["--url", "linkedin.com/in/example"]),
            ("company-enrich", "file", "company.json", []),
        ]:
            with self.subTest(command=command):
                args = self.parser.parse_args([command, filename] + extra)
                self.assertEqual(str(getattr(args, target)), filename)

    def test_registry_before_or_after_command(self):
        for argv in [
            ["--registry", "custom.json", "list"],
            ["list", "--registry", "custom.json"],
            ["--registry", "custom.json", "list", "--registry", "custom.json"],
        ]:
            self.assertEqual(self.parser.parse_args(argv).registry, Path("custom.json"))

    def test_ambiguous_or_abbreviated_inputs_never_execute(self):
        cases = [
            ["message", "--url", "linkedin.com/in/a", "--mark"],
            ["message", "linkedin.com/in/a", "--url", "linkedin.com/in/b"],
            ["profile", "a.html", "--html", "b.html"],
            ["--registry", "a.json", "list", "--registry", "b.json"],
            ["save-profile", "--url", "linkedin.com/in/a", "--file", "-", "--review-file", "-"],
            ["review-batch", "decisions.json"],
            ["priority", "decisions.json"],
            ["top", "--limit", "0"],
        ]
        for argv in cases:
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as error:
                    self.parser.parse_args(argv)
                self.assertEqual(error.exception.code, 2)
                payload = json.loads(output.getvalue())
                self.assertEqual(payload["code"], "invalid_arguments")
                self.assertIn("help", payload["next_action"]["argv"])
                if argv[0] == "top":
                    self.assertIn("positive integer", payload["message"])

    def test_contextual_help_and_registry_preservation(self):
        with redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit):
            self.parser.parse_args(
                ["message", "--registry", "custom.json", "--url", "linkedin.com/in/a", "--mark"]
            )
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["next_action"]["argv"][-2:], ["help", "message"])
        self.assertIn("custom.json", payload["next_action"]["argv"])
