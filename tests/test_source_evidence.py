"""Exact source evidence uses synthetic local PDFs and no model or broker."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

import pymupdf
import source_bundle
import source_evidence as evidence
from strategy_spec import bind_strategy_spec


class SourceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.pdf=self.root/'paper.pdf'
        with pymupdf.open() as doc:
            page=doc.new_page()
            page.insert_text((40,50),'Alpha [Page 99] beta gamma delta epsilon zeta eta theta iota kappa lambda')
            doc.new_page()  # A real physical blank page.
            doc.new_page().insert_text((40,50),'Unrelated weather observations and cloud cover.')
            doc.save(self.pdf)
        self.source=source_bundle.build_source(self.pdf,chunk_size=9,overlap=0)
        self.spec={'schema_version':1,'title':'Fixture','claims':[
            {'topic':'entry','status':'paper_claim','statement':'An invented trading rule.','pages':[1]},
            {'topic':'hypothesis','status':'inference','statement':'A separate hypothesis.','pages':[3]}]}
        self.bound=bind_strategy_spec(self.spec,source_sha256=self.source.document_sha256,page_count=self.source.page_count)
        self.review=evidence.new_review(self.source,self.bound)

    def add(self,review=None,index=1,chunk=None,relation='supports',notes='human note'):
        return evidence.add_finding(self.review if review is None else review,self.source,self.bound,
            claim_index=index,chunk_id=(chunk or self.source.chunks[0]).chunk_id,relation=relation,notes=notes)

    def test_physical_page_and_exact_extracted_offsets(self):
        self.assertEqual(self.source.page_count,3)
        self.assertEqual(self.source.pages[1],'')
        self.assertIn('[Page 99]',self.source.pages[0])
        self.assertEqual({x.page for x in self.source.chunks},{1,3})
        chunk=next(x for x in self.source.chunks if x.page==3)
        finding=self.add(chunk=chunk)['findings'][0]
        self.assertEqual(finding['page'],3)
        self.assertEqual(finding['quote'],self.source.pages[2][finding['start']:finding['end']])
        for key,value in [('page',1),('start',finding['start']+1),('end',finding['end']+1),('quote','changed')]:
            changed=self.add(chunk=chunk);changed['findings'][0][key]=value
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'no longer matches'):
                evidence.validate_review(changed,self.source,self.bound)

    def test_judgment_does_not_rewrite_claim_or_verify_semantics(self):
        original=deepcopy(self.bound)
        unrelated=next(x for x in self.source.chunks if x.page==3)
        result=self.add(chunk=unrelated,relation='supports')
        self.assertEqual(result['findings'][0]['relation'],'supports')
        self.assertEqual(self.bound,original)
        self.assertEqual(self.bound['spec']['claims'][0]['status'],'paper_claim')
        self.assertIn('do not verify',result['notice'])

    def test_upsert_limit_and_remove_are_per_claim(self):
        review=self.review
        for chunk in self.source.chunks[:5]:review=self.add(review,chunk=chunk)
        self.assertEqual(len(review['findings']),5)
        review=self.add(review,chunk=self.source.chunks[0],relation='unclear',notes='revised')
        self.assertEqual(len(review['findings']),5)
        self.assertEqual(review['findings'][0]['notes'],'revised')
        with self.assertRaisesRegex(ValueError,'five passages'):
            self.add(review,chunk=self.source.chunks[5])
        review=self.add(review,index=2,chunk=self.source.chunks[0])
        self.assertEqual(len(review['findings']),6)
        review=evidence.remove_finding(review,self.source,self.bound,claim_index=1,chunk_id=self.source.chunks[0].chunk_id)
        self.assertEqual(len(review['findings']),5)
        self.assertTrue(any(row['claim_index']==2 for row in review['findings']))
        with self.assertRaisesRegex(ValueError,'No judgment'):
            evidence.remove_finding(review,self.source,self.bound,claim_index=1,chunk_id=self.source.chunks[0].chunk_id)

    def test_duplicate_finding_and_invalid_claim_indices_are_rejected(self):
        review=self.add();review['findings'].append(deepcopy(review['findings'][0]))
        with self.assertRaisesRegex(ValueError,'Duplicate'):evidence.validate_review(review,self.source,self.bound)
        for value in (True,0,3,'1'):
            with self.subTest(value=value),self.assertRaises(ValueError):self.add(index=value)

    def test_spec_pdf_policy_and_library_changes_invalidate_review(self):
        review=self.add()
        changed=deepcopy(self.bound);changed['spec']['claims'][0]['statement']='Changed claim.'
        with self.assertRaisesRegex(ValueError,'interpretation changed'):evidence.validate_review(review,self.source,changed)
        for changes in ({'library_version':'new'}, {'extraction_policy':'new'}, {'chunk_size':10}):
            with self.subTest(changes=changes),self.assertRaisesRegex(ValueError,'changed'):
                evidence.validate_review(review,replace(self.source,**changes),self.bound)
        with self.pdf.open('ab') as stream:stream.write(b'changed')
        with self.assertRaises(ValueError):evidence.save_review(self.root/'out.json',review,pdf_path=self.pdf,bound=self.bound)
        self.assertFalse((self.root/'out.json').exists())

    def test_types_timestamps_and_relations_are_checked(self):
        original=self.add()
        for key,value in [('claim_index',True),('page',True),('start',True),('end',True),
                          ('reviewed_at_utc',True),('reviewed_at_utc','2026-01-01T12:00:00'),
                          ('reviewed_at_utc','2026-01-01T12:00:00-05:00'),('relation','approved')]:
            changed=deepcopy(original);changed['findings'][0][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                evidence.validate_review(changed,self.source,self.bound)
        invalid=deepcopy(original);invalid['format_version']=True
        with self.assertRaises(ValueError):evidence.validate_review(invalid,self.source,self.bound)

    def test_save_load_no_overwrite_and_changed_quote_rejected(self):
        path=self.root/'review.json';review=self.add()
        evidence.save_review(path,review,pdf_path=self.pdf,bound=self.bound)
        old=path.read_bytes()
        with self.assertRaises(FileExistsError):evidence.save_review(path,review,pdf_path=self.pdf,bound=self.bound)
        self.assertEqual(path.read_bytes(),old)
        loaded,source=evidence.load_review(path,pdf_path=self.pdf,bound=self.bound)
        self.assertEqual(loaded,review);self.assertEqual(source,self.source)
        altered=json.loads(old);altered['findings'][0]['quote']='fabricated'
        path.write_text(json.dumps(altered),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'no longer matches'):
            evidence.load_review(path,pdf_path=self.pdf,bound=self.bound)

    def test_duplicate_json_and_malformed_source_settings_fail_closed(self):
        path=self.root/'review.json';path.write_text('{"format_version":1,"format_version":1}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'duplicate'):evidence.load_review(path,pdf_path=self.pdf,bound=self.bound)
        review=self.add();review['source']['chunk_size']=True
        path.write_text(json.dumps(review),encoding='utf-8')
        with self.assertRaises(ValueError):evidence.load_review(path,pdf_path=self.pdf,bound=self.bound)

    def test_notices_refresh_without_changing_research_identity(self):
        review=self.add();review['notice']='Old review wording.'
        old_bound=deepcopy(self.bound);old_bound['notice']='Old model notice.'
        refreshed=evidence.validate_review(review,self.source,old_bound)
        self.assertEqual(refreshed['notice'],evidence.NOTICE)
        self.assertEqual(refreshed['spec_sha256'],self.review['spec_sha256'])
        self.assertEqual(refreshed['findings'],review['findings'])


if __name__=='__main__':unittest.main()
