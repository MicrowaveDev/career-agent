"""Flexible spelling, explicit actions: parser and temporary-registry checks."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import contacts


class CLIInputs(unittest.TestCase):
    def setUp(self):
        self.parser, _ = contacts.build_parser()

    def test_positional_url_aliases_keep_existing_flags(self):
        url = 'https://www.linkedin.com/in/example/'
        for command, extra in [('get', []), ('message', []), ('mark-sent', []), ('archive-html', []),
                               ('update', ['--resume', 'ai']), ('add', ['--name', 'Example', '--role', 'hr', '--resume', 'bn']),
                               ('review', ['--batch-id', 'b', '--decision', 'approved', '--reviewer', 'agent', '--reason', 'Reason'])]:
            with self.subTest(command=command):
                self.assertEqual(self.parser.parse_args([command, url] + extra).url, url)
                self.assertEqual(self.parser.parse_args([command, '--url', url] + extra).url, url)

    def test_single_file_aliases(self):
        for command, target, filename, extra in [('profile', 'html', 'profile.html', []), ('collect', 'html', 'profile.html', []),
                                                  ('save-profile', 'file', 'profile.json', ['--url', 'linkedin.com/in/example']),
                                                  ('company-enrich', 'file', 'company.json', [])]:
            with self.subTest(command=command):
                args = self.parser.parse_args([command, filename] + extra)
                self.assertEqual(str(getattr(args, target)), filename)

    def test_registry_before_or_after_command(self):
        for argv in [ ['--registry', 'custom.json', 'list'], ['list', '--registry', 'custom.json'],
                     ['--registry', 'custom.json', 'list', '--registry', 'custom.json'] ]:
            self.assertEqual(self.parser.parse_args(argv).registry, Path('custom.json'))

    def test_ambiguous_or_abbreviated_inputs_never_execute(self):
        cases = [ ['message', '--url', 'linkedin.com/in/a', '--mark'],
                  ['message', 'linkedin.com/in/a', '--url', 'linkedin.com/in/b'],
                  ['profile', 'a.html', '--html', 'b.html'],
                  ['--registry', 'a.json', 'list', '--registry', 'b.json'],
                  ['save-profile', '--url', 'linkedin.com/in/a', '--file', '-', '--review-file', '-'],
                  ['review-batch', 'decisions.json'], ['priority', 'decisions.json'],
                  ['top', '--limit', '0'] ]
        for argv in cases:
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as error:
                    self.parser.parse_args(argv)
                self.assertEqual(error.exception.code, 2)
                payload = json.loads(output.getvalue())
                self.assertEqual(payload['code'], 'invalid_arguments')
                self.assertIn('help', payload['next_action']['argv'])
                if argv[0] == 'top':
                    self.assertIn('positive integer', payload['message'])

    def test_contextual_help_and_registry_preservation(self):
        with redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit):
            self.parser.parse_args(['message', '--registry', 'custom.json', '--url', 'linkedin.com/in/a', '--mark'])
        payload = json.loads(output.getvalue())
        self.assertEqual(payload['next_action']['argv'][-2:], ['help', 'message'])
        self.assertIn('custom.json', payload['next_action']['argv'])

    def test_json_stdin_in_additional_sources(self):
        with patch.object(sys, 'stdin', io.StringIO('{"name":"Example"}')):
            args = self.parser.parse_args(['add', 'linkedin.com/in/a', '--name', 'A', '--role', 'hr', '--resume', 'bn', '--company-file', '-'])
            self.assertEqual(contacts.company_input(args), {'name': 'Example'})
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / 'contacts.json'; registry.write_text('[]')
            args = self.parser.parse_args(['priority', '--registry', str(registry), '--apply', '-'])
            payload = {'reviewer': 'agent', 'priorities': []}
            with patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))), patch.object(contacts.priorities, 'apply_priorities', return_value={}) as apply:
                contacts.execute(args)
            self.assertEqual(apply.call_args.args[1], payload)
        with patch.object(sys, 'stdin', io.StringIO('{broken')):
            with self.assertRaisesRegex(ValueError, '--review-file: invalid JSON at line'):
                contacts.read_json_source('-', '--review-file')

    def test_find_errors_are_structured_and_do_not_mutate_registry(self):
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / 'contacts.json'; registry.write_text('[]')
            before = registry.read_bytes()
            for names in [[], ['[invalid]'], ['--names', 'One,,Two'], ['--names', 'One', '--names-file', '-']]:
                result = subprocess.run([sys.executable, str(contacts.BASE / 'contacts.py'), '--registry', str(registry), 'find'] + names,
                                        input='[]', capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(json.loads(result.stderr)['ok'])
                self.assertEqual(registry.read_bytes(), before)
