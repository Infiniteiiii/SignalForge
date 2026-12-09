import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pymupdf
import ollama
import research_retrieval as research
from source_bundle import build_source
from strategy_spec import verify_bound_spec


SPEC={'schema_version':1,'title':'Fictional note','claims':[
    {'topic':'Entry','status':'paper_claim','statement':'A described condition.','pages':[3]},
    {'topic':'Costs','status':'unknown','statement':'Not established in these excerpts.','pages':[]}]}


class Response(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self,*args): self.close()


class RetrievedResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.pdf=Path(self.temp.name)/'note.pdf'
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40,50),'Fictional title. Literal [Page 99] inside text.')
            pdf.new_page()
            pdf.new_page().insert_text((40,50),'Entry and exit conditions for review.')
            pdf.save(self.pdf)
        self.source=build_source(self.pdf)

    def fake_index(self):
        return SimpleNamespace(model='embeddinggemma:300m',digest='a'*64,cache_hit=True)

    def test_context_uses_current_exact_passages_and_physical_pages(self):
        hit=SimpleNamespace(passage=self.source.chunks[-1],score=0.8)
        with patch('local_retrieval.build_index',return_value=self.fake_index()) as index, \
             patch('local_retrieval.search_many',return_value=((hit,),)*len(research.TOPIC_QUERIES)) as search:
            result=research.retrieve_context(self.source,cache_path=Path(self.temp.name)/'cache.sqlite3')
        body=json.loads(result.text)
        self.assertEqual(result.included_pages,(1,3))
        self.assertEqual(len(result.passages),2)
        self.assertEqual(body['passages'][1]['text'],self.source.pages[2])
        self.assertEqual(body['passages'][1]['physical_page'],3)
        self.assertIn('[Page 99]',body['passages'][0]['text'])
        self.assertIn('omissions',body['coverage'])
        self.assertEqual(search.call_count,1)
        self.assertTrue(result.cache_hit); index.assert_called_once()

    def test_no_readable_text_and_wrong_retrieval_passage_stop(self):
        from dataclasses import replace
        with patch('local_retrieval.build_index') as build:
            with self.assertRaisesRegex(ValueError,'OCR'):
                research.retrieve_context(replace(self.source,chunks=()))
            build.assert_not_called()
        bad=replace(self.source.chunks[-1],text='Unrelated substituted text')
        with patch('local_retrieval.build_index',return_value=self.fake_index()), \
             patch('local_retrieval.search_many',return_value=((SimpleNamespace(passage=bad),),)):
            with self.assertRaisesRegex(ValueError,'current PDF'): research.retrieve_context(self.source)

    def test_selection_respects_byte_and_passage_budget(self):
        from dataclasses import replace
        large=tuple(replace(self.source.chunks[0],chunk_id=str(i),text='🪴'*1000,start=i*1000,end=(i+1)*1000)
                    for i in range(24))
        source=replace(self.source,chunks=large)
        groups=tuple(tuple(SimpleNamespace(passage=p) for p in large[i:i+4]) for i in range(0,24,4))
        with patch('local_retrieval.build_index',return_value=self.fake_index()), \
             patch('local_retrieval.search_many',return_value=groups):
            result=research.retrieve_context(source)
        self.assertLessEqual(len(result.text.encode('utf-8')),research.MAX_CONTEXT_BYTES)
        self.assertLessEqual(len(result.passages),research.MAX_PASSAGES)
        self.assertLess(len(result.passages),len(large))

    def test_model_uses_separate_prompt_and_rejects_unsupplied_citations(self):
        request_data=[]
        class Opener:
            def open(inner,request,timeout):
                request_data.append(json.loads(request.data))
                body={'done':True,'done_reason':'stop','prompt_eval_count':80,
                      'message':{'content':json.dumps(SPEC)}}
                return Response(json.dumps(body).encode())
        with patch('ollama.urllib.request.build_opener',return_value=Opener()):
            result=ollama.interpret_retrieved_with_stats('excerpts',page_count=3,included_pages=(1,3))
            with self.assertRaisesRegex(ValueError,'outside the selected'):
                ollama.interpret_retrieved_with_stats('excerpts',page_count=3,included_pages=(1,))
        self.assertEqual(result.stats.prompt_version,'structured-retrieved-v1')
        payload=request_data[0]
        self.assertIn('not the complete paper',payload['messages'][0]['content'])
        self.assertEqual(payload['format']['properties']['claims']['items']['properties']['pages']['items']['enum'],[1,3])
        self.assertNotIn('tools',payload)

    def test_complete_handoff_retains_schema_and_partial_context_notice(self):
        context=research.RetrievedContext('excerpts',(self.source.chunks[-1],),2,3,'embeddinggemma:300m','a'*64,True)
        model=SimpleNamespace(spec=SPEC,stats=SimpleNamespace(stage='completed'))
        with patch('ollama_service.ensure_ready') as ready, \
             patch('research_retrieval.retrieve_context',return_value=context), \
             patch('ollama.interpret_retrieved_with_stats',return_value=model) as infer:
            result=research.interpret_pdf_with_retrieval(self.pdf)
        self.assertEqual(result.bound_spec['spec'],SPEC)
        self.assertIn('Retrieval can omit material rules',result.bound_spec['notice'])
        self.assertEqual(verify_bound_spec(result.bound_spec,source_sha256=self.source.document_sha256,page_count=3),result.bound_spec)
        self.assertEqual(ready.call_count,2)
        infer.assert_called_once_with('excerpts',page_count=3,included_pages=(3,))

    def test_pdf_change_during_model_discards_interpretation(self):
        context=research.RetrievedContext('excerpts',(self.source.chunks[-1],),2,3,'embeddinggemma:300m','a'*64,False)
        def change(*args,**kwargs):
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((40,50),'Changed document')
                pdf.save(self.pdf)
            return SimpleNamespace(spec=SPEC,stats=None)
        with patch('ollama_service.ensure_ready'), \
             patch('research_retrieval.retrieve_context',return_value=context), \
             patch('ollama.interpret_retrieved_with_stats',side_effect=change):
            with self.assertRaisesRegex(ValueError,'changed'):
                research.interpret_pdf_with_retrieval(self.pdf)


if __name__=='__main__': unittest.main()
