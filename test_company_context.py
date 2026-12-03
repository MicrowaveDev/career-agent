"""Conditional company subagent evidence and one-write reviewed HTML import."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import contacts
import company_context
from test_html_profile import FIXTURE, URL

COMPANY='''<html><head><link rel="canonical" href="https://acme.example/careers"><title>Acme careers</title><script>doNotExecute()</script></head><body><main><h1>Acme careers</h1><article><h2>Senior Node.js Engineer</h2><p>We are hiring a Senior Node.js Engineer for our API platform.</p><a href="/jobs/123">Senior Node.js Engineer</a></article><p>We develop AI-powered business applications.</p></main></body></html>'''


class CompanyContext(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.profile=self.root/'profile.html';self.profile.write_text(FIXTURE.replace('Senior Full Stack Engineer','Talent Partner').replace('Vue &amp; Node.js applications.','Technical recruiting.').replace('Engineer at Example - Present','Talent Partner at Acme - Present'))
        self.company=self.root/'company.html';self.company.write_text(COMPANY)
        self.registry=self.root/'contacts.json';self.registry.write_text('[]\n')
        self.parser,_=contacts.build_parser()

    def args(self,*flags):return self.parser.parse_args(['--registry',str(self.registry),*flags])

    def snapshot(self,with_company=True):
        value=contacts.local_html_profile(self.profile)
        value['company_evidence']=[company_context.company_html(self.company,contacts.now)] if with_company else []
        self.snapshot_file=self.root/'snapshot.json';self.snapshot_file.write_text(json.dumps(value));return value

    def review(self,snapshot,scope='company_context'):
        return {'profile_sha256':snapshot['html_sha256'],'reviewer':'profile-agent','decision':'approved','reason':'Technical recruiting; company direction supports a relevant backend introduction, scope ownership unknown. Priority 2; local HTML source.',
                'role':'hr','resume':'bn','priority':2,'company':'Acme','recruiting_scope':scope,'company_assessment':None}

    def assessment(self,snapshot):
        item=snapshot['company_evidence'][0]
        return {'reviewer':'company-agent','company_name':'Acme','reason':'Saved careers page explicitly presents a backend opening. Recruiter ownership and eligibility are not established.',
                'recommended_resume':'bn','observed_vacancies':[{'title':'Senior Node.js Engineer','source_sha256':item['html_sha256'],'evidence_quote':'We are hiring a Senior Node.js Engineer for our API platform.','url':'https://acme.example/jobs/123'}],
                'potential_directions':['AI application engineering is a possible product direction, not a confirmed vacancy.'],
                'source_hashes':[item['html_sha256']],'limitations':['Saved file freshness and recruiter ownership unknown.']}

    def apply(self,decision):
        path=self.root/'review.json';path.write_text(json.dumps(decision))
        return contacts.execute(self.args('save-profile','--file',str(self.snapshot_file),'--url',URL,'--review-file',str(path)))

    def test_explicit_sent_html_refresh_preserves_send_metadata(self):
        snapshot=self.snapshot(False)
        decision=self.review(snapshot, scope='unknown')
        self.apply(decision)
        contacts.execute(self.args('mark-sent', URL, '--source', 'message_request'))
        before=json.loads(self.registry.read_text())[0]
        with self.assertRaisesRegex(ValueError, 'refresh-sent'):
            self.apply(decision)
        path=self.root/'review.json'; path.write_text(json.dumps(decision))
        result=contacts.execute(self.args('save-profile', '--file', str(self.snapshot_file), '--url', URL,
                                         '--review-file', str(path), '--refresh-sent'))
        after=json.loads(self.registry.read_text())[0]
        self.assertTrue(result['review_applied'])
        self.assertEqual(after['review_status'], 'approved')
        for key in ('sent_at','sent_source','sent_at_basis','send_recorded_at','sent_company','previous_message','channel'):
            self.assertEqual(after.get(key),before.get(key))
        raw=self.registry.read_bytes()
        with self.assertRaisesRegex(ValueError, 'requires --review-file'):
            contacts.execute(self.args('save-profile', '--file', str(self.snapshot_file), '--url', URL, '--refresh-sent'))
        self.assertEqual(self.registry.read_bytes(),raw)

    def test_company_parser_reads_local_text_and_observed_links_only(self):
        with patch('subprocess.run') as process:
            evidence=company_context.company_html(self.company,contacts.now)
            process.assert_not_called()
        self.assertIn('Senior Node.js Engineer',evidence['text'])
        self.assertNotIn('doNotExecute',evidence['text'])
        self.assertEqual(evidence['links'][0]['url'],'https://acme.example/jobs/123')
        self.assertFalse(evidence['live_verified'])
        with self.assertRaises(ValueError):company_context.company_html(self.profile,contacts.now)

    def test_export_creates_clean_context_task_without_importing(self):
        before=self.registry.read_bytes();folder=self.root/'package'
        args=self.args('profile','--html',str(self.profile),'--company-html',str(self.company),'--export-review',str(folder),'--summary')
        result=contacts.execute(args);data=contacts.output_data(args,result);action=contacts.next_action(args,result)
        self.assertEqual(action['type'],'subagent')
        self.assertIn('--review-file',action['apply_argv'])
        template=json.loads((folder/'review.json').read_text())
        self.assertIsNone(template['reviewer']);self.assertIsNone(template['recruiting_scope'])
        self.assertTrue(Path(data['review_package']['snapshot_file']).is_file())
        self.assertEqual(self.registry.read_bytes(),before)

    def test_company_context_is_saved_with_review_priority_in_one_write(self):
        snapshot=self.snapshot();decision=self.review(snapshot);decision['company_assessment']=self.assessment(snapshot)
        with patch.object(contacts,'save_registry',wraps=contacts.save_registry) as save:
            result=self.apply(decision)
        self.assertEqual(save.call_count,1)
        row=result['contact'];self.assertTrue(result['review_applied']);self.assertEqual(row['review_status'],'approved')
        self.assertEqual(row['review']['recruiting_scope'],'company_context')
        self.assertEqual(row['priority'],2);self.assertEqual(row['company_assessment']['reviewer'],'company-agent')
        self.assertIsNone(row['sent_at']);self.assertEqual(row['channel'],'unknown')
        self.assertEqual(contacts.execute(self.args('top'))['contacts'][0]['linkedin_url'],URL)

    def test_invalid_or_unanalysed_company_context_never_writes(self):
        snapshot=self.snapshot();base=self.review(snapshot);bad=[]
        bad.append(dict(base,recruiting_scope='unknown'))
        missing=deepcopy(base);missing['company_assessment']=self.assessment(snapshot);missing['company_assessment']['reviewer']='profile-agent';bad.append(missing)
        quote=deepcopy(base);quote['company_assessment']=self.assessment(snapshot);quote['company_assessment']['observed_vacancies'][0]['evidence_quote']='Invented React vacancy that does not exist';bad.append(quote)
        link=deepcopy(base);link['company_assessment']=self.assessment(snapshot);link['company_assessment']['observed_vacancies'][0]['url']='https://fake.example/job';bad.append(link)
        stale=deepcopy(base);stale['company_assessment']=self.assessment(snapshot);stale['company_assessment']['source_hashes']=['stale'];bad.append(stale)
        for value in bad:
            with self.subTest(value=value),self.assertRaises(ValueError):self.apply(value)
            self.assertEqual(json.loads(self.registry.read_text()),[])

    def test_clear_scope_skips_company_subagent_and_missing_company_html_stays_unknown(self):
        snapshot=self.snapshot();decision=self.review(snapshot,scope='clear');result=self.apply(decision)
        self.assertNotIn('company_assessment',result['contact'])
        self.registry.write_text('[]\n');snapshot=self.snapshot(False);decision=self.review(snapshot,scope='unknown');decision['priority']=3
        result=self.apply(decision);self.assertEqual(result['contact']['review']['recruiting_scope'],'unknown')
        self.assertNotIn('company_assessment',result['contact'])

    def test_incomplete_review_rejected_and_skipped_needs_no_priority(self):
        snapshot=self.snapshot(False);decision=self.review(snapshot,scope='unknown');decision['priority']=None
        with self.assertRaises(ValueError):self.apply(decision)
        self.assertEqual(json.loads(self.registry.read_text()),[])
        decision['decision']='skipped';result=self.apply(decision)
        self.assertEqual(result['contact']['review_status'],'skipped');self.assertNotIn('priority',result['contact'])

    def test_collect_review_file_can_import_without_manual_role_resume(self):
        snapshot=self.snapshot(False);decision=self.review(snapshot,scope='unknown');path=self.root/'review.json';path.write_text(json.dumps(decision))
        result=contacts.execute(self.args('collect','--html',str(self.profile),'--review-file',str(path)))
        self.assertTrue(result['created']);self.assertEqual(result['contact']['role'],'hr');self.assertEqual(result['contact']['resume'],'bn')
