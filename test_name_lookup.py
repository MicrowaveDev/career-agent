import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import name_lookup


class NameLookup(unittest.TestCase):
    def test_accents_case_punctuation_and_unicode(self):
        rows = [{'name': 'José Example', 'linkedin_url': 'jose'}, {'name': '\u0418\u0432\u0430\u043d \u041f\u0435\u0442\u0440\u043e\u0432', 'linkedin_url': 'ivan'}]
        result = name_lookup.lookup(rows, [' JOSE  EXAMPLE ', '\u0438\u0432\u0430\u043d \u043f\u0435\u0442\u0440\u043e\u0432'])
        self.assertEqual(result['counts']['found'], 2)
        self.assertFalse(result['identity_verified'])

    def test_partial_names_initials_and_ambiguity(self):
        rows = [{'name': 'Alice Lima'}, {'name': 'Alice Lopes'}, {'name': 'Morgan Felix Sam Example'}]
        result = name_lookup.lookup(rows, ['Alice L.', 'Morgan F.S. Example', 'Morgan Example', 'Alice Sample'])
        self.assertEqual([r['status'] for r in result['results']], ['ambiguous', 'possible_match', 'possible_match', 'not_found'])
        self.assertEqual(len(result['results'][0]['matches']), 2)
        self.assertEqual(result['not_found_names'], ['Alice Sample'])
        self.assertEqual(name_lookup.lookup([{'name': 'Ana'}, {'name': 'Ana'}], ['Ana'])['results'][0]['status'], 'ambiguous')
        self.assertEqual(name_lookup.lookup([{'name': 'Joana Silva'}], ['Ana Silva'])['not_found_names'], ['Ana Silva'])

    def test_invalid_queries(self):
        for names in ([], [''], ['...'], ['Ana', None], 'Ana'):
            with self.subTest(names=names), self.assertRaises(ValueError):
                name_lookup.lookup([], names)

    def test_cli_batch_and_stdin_are_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / 'contacts.json'
            registry.write_text(json.dumps([{'name': 'Jose Example', 'linkedin_url': 'https://www.linkedin.com/in/jose-example/', 'role': 'hr', 'resume': 'bn', 'added_at': '2026-12-01T00:00:00Z', 'sent_at': None}]))
            before = registry.read_bytes()
            prefix = [sys.executable, str(Path(__file__).with_name('contacts.py')), '--registry', str(registry), 'find']
            for argv, data in [(['Jose Example', 'Alice Sample'], None), (['--names', 'Jose Example', 'Alice Sample'], None), (['--names', 'Jose Example,Alice Sample'], None), (['Jose Example, Alice Sample'], None), (['[\"Jose Example\", \"Alice Sample\"]'], None), (['--names', 'Jose Example', '--names', 'Alice Sample'], None), (['--names-file', '-'], json.dumps(['Jose Example', 'Alice Sample']))]:
                response = subprocess.run(prefix + argv, input=data, capture_output=True, text=True)
                self.assertEqual(response.returncode, 0, response.stderr)
                payload = json.loads(response.stdout)
                self.assertEqual(payload['code'], 'name_matches_ready')
                self.assertEqual(payload['data']['not_found_names'], ['Alice Sample'])
                self.assertEqual(payload['data']['results'][0]['matches'][0]['resume'], 'bn')
                self.assertEqual(registry.read_bytes(), before)
