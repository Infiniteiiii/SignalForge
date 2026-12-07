import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

import pymupdf

import ollama
from paper_reader import extract_pdf, extract_pdf_with_page_count
from strategy_spec import (bind_strategy_spec, parse_strategy_spec, strategy_spec_warnings,
                           validate_strategy_spec, verify_bound_spec)


class StrategySpecTests(unittest.TestCase):
    def setUp(self):
        self.spec={'schema_version':1,'title':None,'claims':[
            {'topic':'Multi-asset futures','status':'paper_claim','statement':'Cross-asset ranking described.','pages':[1,3]},
            {'topic':'Uncertain execution','status':'unknown','statement':'Fill timing is not established.','pages':[]},
            {'topic':'Review interpretation','status':'inference','statement':'Potential exposure to liquidity risk.','pages':[]}]}

    def test_nonstandard_strategy_and_explicit_unknown_are_preserved(self):
        value=parse_strategy_spec(json.dumps(self.spec),page_count=3)
        self.assertEqual(value,self.spec)
        self.assertIn('unknown',value['claims'][1]['status'])
        self.assertIn('unresolved unknown',' '.join(strategy_spec_warnings(value,page_count=3)))
        value['claims'][0]['statement']='Changed copy'
        self.assertEqual(self.spec['claims'][0]['statement'],'Cross-asset ranking described.')

    def test_missing_citation_warns_without_claiming_verification(self):
        self.spec['claims'][0]['pages']=[]
        self.assertIn('no suggested page',' '.join(strategy_spec_warnings(self.spec)))
        self.assertIn('unverified',' '.join(strategy_spec_warnings(self.spec)))

    def test_invalid_or_ambiguous_json_and_pages_rejected(self):
        with self.assertRaisesRegex(ValueError,'Duplicate JSON'):
            parse_strategy_spec('{"schema_version":1,"title":null,"claims":[],"claims":[]}')
        for pages in ([0],[True],[4],[1,1],['1']):
            with self.subTest(pages=pages):
                value=json.loads(json.dumps(self.spec));value['claims'][0]['pages']=pages
                with self.assertRaises(ValueError): validate_strategy_spec(value,page_count=3)
        for update in ({'schema_version':True},{'extra':'ignored'},{'claims':[]}):
            with self.subTest(update=update),self.assertRaises(ValueError):
                validate_strategy_spec({**self.spec,**update},page_count=3)
        bad=json.loads(json.dumps(self.spec));bad['claims'][0]['statement']='\x1b[31m'
        with self.assertRaisesRegex(ValueError,'control'): validate_strategy_spec(bad)

    def test_source_bound_envelope_rejects_changed_paper(self):
        bound=bind_strategy_spec(self.spec,source_sha256='a'*64,page_count=3)
        self.assertEqual(verify_bound_spec(bound,source_sha256='a'*64,page_count=3),bound)
        bound['notice']='Earlier version warning.'
        self.assertEqual(verify_bound_spec(bound,source_sha256='a'*64,page_count=3)['notice'],'Earlier version warning.')
        malformed={**bound,'page_count':True}
        with self.assertRaises(ValueError): verify_bound_spec(malformed,source_sha256='a'*64,page_count=3)
        with self.assertRaisesRegex(ValueError,'checksum or page count'):
            verify_bound_spec(bound,source_sha256='b'*64,page_count=3)
        with self.assertRaises(ValueError): verify_bound_spec(bound,source_sha256='a'*64,page_count=2)

    def test_page_count_reader_preserves_existing_text_interface(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'paper.pdf'
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((72,72),'First page')
                pdf.new_page().insert_text((72,72),'Second page')
                pdf.save(path)
            text,count=extract_pdf_with_page_count(path)
            self.assertEqual(count,2)
            self.assertIn('[Page 2]',text)
            self.assertEqual(extract_pdf(path),text)

    def test_local_model_returns_unexecuted_description(self):
        body={'done':True,'done_reason':'stop','prompt_eval_count':100,
              'message':{'content':json.dumps(self.spec)}}
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self,*args): self.close()
        class Opener:
            def open(self,request,timeout):
                self.request=request; self.timeout=timeout
                return Response(json.dumps(body).encode())
        opener=Opener()
        with patch('ollama.urllib.request.build_opener',return_value=opener):
            result=ollama.interpret_structured('[Page 1] untrusted content',page_count=3)
        self.assertEqual(result,self.spec)
        self.assertEqual(opener.request.full_url,'http://127.0.0.1:11434/api/chat')
        request=json.loads(opener.request.data)
        from strategy_spec import strategy_json_schema
        self.assertEqual(request['format'],strategy_json_schema(3))
        self.assertNotIn('tools',request)

    def test_local_model_rejects_invalid_or_incomplete_response(self):
        body={'done':True,'done_reason':'length','prompt_eval_count':100,
              'message':{'content':json.dumps(self.spec)}}
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self,*args): self.close()
        class Opener:
            def open(self,request,timeout): return Response(json.dumps(body).encode())
        with patch('ollama.urllib.request.build_opener',return_value=Opener()):
            with self.assertRaisesRegex(ValueError,'complete'): ollama.interpret_structured('paper',page_count=3)
        class Offline:
            def open(self,request,timeout): raise URLError('offline')
        with patch('ollama.urllib.request.build_opener',return_value=Offline()):
            with self.assertRaisesRegex(ValueError,'Could not reach'): ollama.interpret_structured('paper',page_count=3)


if __name__=='__main__': unittest.main()
