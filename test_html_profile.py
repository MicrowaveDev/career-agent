"""Offline HTML import and registry contracts; no browser/network interaction."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import contacts

URL = 'https://www.linkedin.com/in/alice/'
FIXTURE = '''<!doctype html><html><head><meta charset="utf-8"><link rel="canonical" href="URL">
<meta property="og:url" content="URL"><script>throw new Error('do not run');</script>
<link rel="stylesheet" href="https://invalid.example/style.css"></head><body><main>
<section><h1>Alice Example</h1><p>Senior Full Stack Engineer</p><p>Example City</p><button>Message</button></section>
<section><div id="about"></div><h2><span aria-hidden="true">About</span><span class="visually-hidden">About</span></h2><p>Vue &amp; Node.js applications.</p></section>
<section><div id="experience"></div><h2>Experience</h2><p>Engineer at Example - Present</p><p>Built APIs.</p></section>
<section><h2>Education</h2><p>Example University</p></section>
<aside><h3>Recommendations</h3><a href="https://www.linkedin.com/in/other/">Another person</a></aside>
<div hidden><p>Hidden untrusted filler</p></div></main></body></html>'''.replace('URL', URL)


class SavedProfiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.html = self.root / 'alice.html'
        self.html.write_text(FIXTURE)
        self.registry = self.root / 'contacts.json'
        self.registry.write_text('[]\n')
        self.parser, _ = contacts.build_parser()

    def args(self, *args):
        return self.parser.parse_args(['--registry', str(self.registry), *args])

    def test_extracts_sections_without_executing_or_fetching(self):
        before = self.html.read_bytes()
        with patch('socket.create_connection') as rpc, patch('subprocess.run') as process:
            result = contacts.execute(self.args('profile', '--html', str(self.html)))
            rpc.assert_not_called()
            process.assert_not_called()
        self.assertEqual(result['name'], 'Alice Example')
        self.assertEqual(result['linkedin_url'], URL)
        self.assertEqual(result['source'], 'user_saved_html')
        self.assertIn('Vue & Node.js', result['evidence']['about'])
        self.assertIn('Example - Present', result['evidence']['experience'])
        self.assertNotIn('Another person', result['evidence']['top_card'])
        self.assertNotIn('do not run', json.dumps(result))
        self.assertEqual(result['capture_quality']['status'], 'sufficient')
        self.assertEqual(result['html_sha256'], hashlib.sha256(before).hexdigest())
        self.assertFalse(result['live_verified'])
        self.assertNotIn('role', result)
        self.assertEqual(result['channel'], 'unknown')
        self.assertEqual(self.html.read_bytes(), before)
        self.assertEqual(json.loads(self.registry.read_text()), [])

    def test_modern_topcard_h2_and_div_sections(self):
        self.html.write_text('''<link rel="canonical" href="''' + URL + '''"><main>
<div id="fixtureTopcard"><h2>Alice Example</h2><p>Engineer</p></div>
<div id="profileCardsAboutOnly123"><h2>About</h2><p>Build applications.</p></div>
<div id="profileCardsExperienceOnly123"><h2>Experience</h2><p>Current engineer.</p></div></main>''')
        result = contacts.local_html_profile(self.html)
        self.assertEqual(result['name'], 'Alice Example')
        self.assertIn('Current engineer', result['evidence']['experience'])
        self.assertEqual(result['capture_quality']['status'], 'sufficient')

    def test_url_mismatch_and_conflicting_metadata_never_save(self):
        before = self.registry.read_bytes()
        with self.assertRaises(contacts.WorkflowError) as error:
            contacts.execute(self.args('collect','--html',str(self.html),'--url','https://www.linkedin.com/in/bob/','--role','hr','--resume','fr'))
        self.assertEqual(error.exception.code, 'html_profile_mismatch')
        self.assertEqual(self.registry.read_bytes(), before)
        self.html.write_text(FIXTURE.replace('property="og:url" content="'+URL, 'property="og:url" content="https://www.linkedin.com/in/bob/'))
        with self.assertRaises(contacts.WorkflowError):
            contacts.local_html_profile(self.html, URL)

    def test_metadata_missing_requires_explicit_url(self):
        self.html.write_text(FIXTURE.replace('<link rel="canonical" href="'+URL+'">','').replace('<meta property="og:url" content="'+URL+'">',''))
        with self.assertRaises(contacts.WorkflowError):
            contacts.local_html_profile(self.html)
        result = contacts.local_html_profile(self.html, URL)
        self.assertEqual(result['url_source'], 'user_supplied')
        self.assertTrue(any('supplied by the user' in w for w in result['warnings']))

    def test_missing_and_collapsed_sections_remain_unknown(self):
        self.html.write_text('<link rel="canonical" href="'+URL+'"><main><section><h1>Alice</h1><p>Engineer</p></section><section><h2>About</h2><p>Short ... see more</p></section></main>')
        result = contacts.local_html_profile(self.html)
        self.assertIsNone(result['evidence']['experience'])
        self.assertEqual(result['completeness']['about']['status'], 'collapsed')
        self.assertEqual(result['capture_quality']['status'], 'partial')
        self.assertTrue(any('not evidence of absence' in w for w in result['warnings']))

    def test_rejects_login_search_ambiguous_names_and_non_html(self):
        for content in [FIXTURE.replace(URL, 'https://www.linkedin.com/authwall'),
                        '<main><h1>Sign in</h1></main>', '<main><h1>Alice</h1><h1>Bob</h1></main>', '<html><p>Search results</p></html>']:
            with self.subTest(content=content[:40]):
                self.html.write_text(content)
                with self.assertRaises(ValueError):
                    contacts.local_html_profile(self.html, URL)
        bad = self.root / 'saved.mhtml'; bad.write_text(FIXTURE)
        with self.assertRaises(ValueError):
            contacts.local_html_profile(bad, URL)

    def test_profile_save_and_collect_roundtrip_preserves_source(self):
        output = self.root / 'snapshot.json'
        subprocess.run([sys.executable, str(contacts.BASE/'contacts.py'), '--registry', str(self.registry), 'profile','--html',str(self.html),'--output',str(output)], capture_output=True, text=True, check=True)
        result = contacts.execute(self.args('save-profile','--file',str(output),'--url',URL,'--role','developer','--resume','fr'))
        self.assertTrue(result['created'])
        row = json.loads(self.registry.read_text())[0]
        self.assertEqual(row['review_status'], 'pending')
        self.assertEqual(row['profile_snapshot']['source'], 'user_saved_html')
        self.assertEqual(row['profile_snapshot']['html_file'], str(self.html.resolve()))
        with patch('socket.create_connection') as rpc:
            result = contacts.execute(self.args('collect','--html',str(self.html),'--url',URL,'--role','developer','--resume','fr'))
            rpc.assert_not_called()
        self.assertFalse(result['created'])
        self.assertEqual(len(json.loads(self.registry.read_text())), 1)

    def test_no_default_browser_read_or_overwrite_of_source(self):
        with patch('socket.create_connection') as rpc:
            with self.assertRaises(contacts.WorkflowError) as error:
                contacts.execute(self.args('profile'))
            self.assertEqual(error.exception.code, 'profile_input_required')
            rpc.assert_not_called()
        before = self.html.read_bytes()
        with self.assertRaises(ValueError):
            contacts.execute(self.args('profile','--html',str(self.html),'--output',str(self.html)))
        self.assertEqual(self.html.read_bytes(), before)


class CollectOneCommand(unittest.TestCase):
    setUp = SavedProfiles.setUp
    args = SavedProfiles.args

    def linked(self, *extra):
        company = '<a href="https://www.linkedin.com/company/acme/?trk=profile"><p>Senior Engineer</p><p>Acme · Full-time</p><p>Jan 2025 – Present · 2 years</p></a>'
        old = '<a href="https://www.linkedin.com/company/old/"><p>Engineer</p><p>Old Company</p><p>Jan 2020 – Dec 2024</p></a>'
        text = FIXTURE.replace('<p>Engineer at Example - Present</p>', old+company+''.join(extra))
        # An activity link is not a current employment source.
        text = text.replace('<aside>', '<aside><a href="https://www.linkedin.com/company/noise/"><p>CEO</p><p>Noise</p><p>Jan 2025 – Present</p></a>')
        self.html.write_text(text)

    def test_one_call_infers_url_company_and_saves_full_evidence(self):
        self.linked()
        with patch('socket.create_connection') as rpc:
            args = self.args('collect','--html',str(self.html),'--role','developer','--resume','fr')
            result = contacts.execute(args)
            rpc.assert_not_called()
        contact = result['contact']
        self.assertEqual(contact['linkedin_url'], URL)
        self.assertEqual(contact['company']['name'], 'Acme')
        self.assertEqual(contact['company']['linkedin_url'], 'https://www.linkedin.com/company/acme/')
        self.assertEqual(contact['company']['job_title'], 'Senior Engineer')
        self.assertNotIn('website', contact['company'])
        self.assertEqual(result['collection']['company'], 'extracted_from_current_experience')
        self.assertEqual(len(contact['profile_snapshot']['current_positions']), 1)
        self.assertEqual(contact['review_status'], 'pending')
        self.assertIsNone(contact['sent_at'])
        self.assertEqual(json.loads(self.registry.read_text())[0], contact)

    def test_multiple_current_jobs_are_preserved_without_choosing_company(self):
        self.linked('<a href="https://www.linkedin.com/company/other/"><p>Consultant</p><p>Other</p><p>Jan 2026 – Present</p></a>')
        result = contacts.execute(self.args('collect','--html',str(self.html),'--role','developer','--resume','pr'))
        self.assertNotIn('company', result['contact'])
        self.assertEqual(result['collection']['company'], 'multiple_current_positions')
        self.assertEqual(len(result['contact']['profile_snapshot']['current_positions']), 2)

    def test_same_company_enrichment_preserves_website_notes_and_review(self):
        self.linked()
        result = contacts.execute(self.args('collect','--html',str(self.html),'--role','developer','--resume','fr'))
        row = result['contact']
        row['company']['website'] = 'https://acme.example/'
        row['company']['relationship'] = 'employer'
        row['notes'] = 'Manually verified recruiting context'
        row['review_status'] = 'approved'
        row['review_batch_id'] = 'independent-test-batch'
        row['review'] = {'reviewer':'independent','reason':'Reviewed evidence','at':contacts.now()}
        self.registry.write_text(json.dumps([row]))
        result = contacts.execute(self.args('collect','--html',str(self.html),'--role','developer','--resume','fr'))
        self.assertFalse(result['created'])
        self.assertEqual(result['contact']['company']['website'], 'https://acme.example/')
        self.assertEqual(result['contact']['company']['relationship'], 'employer')
        self.assertEqual(result['contact']['notes'], row['notes'])
        self.assertEqual(result['contact']['review_status'], 'approved')

    def test_company_conflict_requires_explicit_override(self):
        self.linked()
        contacts.execute(self.args('collect','--html',str(self.html),'--role','developer','--resume','fr','--company','Client selected by agent'))
        result = contacts.execute(self.args('collect','--html',str(self.html),'--role','developer','--resume','fr'))
        self.assertEqual(result['contact']['company']['name'], 'Client selected by agent')
        self.assertEqual(result['collection']['company'], 'existing_company_conflict_requires_explicit_override')

    def test_missing_metadata_requires_url_and_does_not_save(self):
        self.html.write_text(FIXTURE.replace('<link rel="canonical" href="'+URL+'">','').replace('<meta property="og:url" content="'+URL+'">',''))
        with self.assertRaises(contacts.WorkflowError) as error:
            contacts.execute(self.args('collect','--html',str(self.html),'--role','hr','--resume','fr'))
        self.assertEqual(error.exception.code, 'html_profile_mismatch')
        self.assertEqual(json.loads(self.registry.read_text()), [])

    def test_collect_infers_url_and_imports_above_former_cap(self):
        self.registry.write_text(json.dumps([{'linkedin_url':'https://www.linkedin.com/in/p-%d/' % i,'name':'Existing','role':'hr','resume':'fr','added_at':contacts.now(),'sent_at':None} for i in range(50)]))
        result = contacts.execute(self.args('collect','--html',str(self.html),'--role','hr','--resume','fr'))
        self.assertTrue(result['created'])
        self.assertEqual(result['contact']['linkedin_url'], URL)
        self.assertFalse(result['daily_quota']['enabled'])
        self.assertEqual(len(json.loads(self.registry.read_text())), 51)
