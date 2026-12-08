import dataclasses
import hashlib
import io
import json
import math
import unittest
from urllib.error import URLError
from unittest.mock import patch

import ollama


SPEC={'schema_version':1,'title':None,'claims':[{'topic':'hypothesis','status':'unknown','statement':'Not stated','pages':[]}]}


class Response(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self,*args): self.close()


class Fake:
    def __init__(self,body): self.body=body; self.requests=[]
    def open(self,request,timeout):
        self.requests.append((request,timeout))
        if isinstance(self.body,Exception): raise self.body
        return Response(self.body if isinstance(self.body,bytes) else json.dumps(self.body).encode())


def body(content=None):
    return {'done':True,'done_reason':'stop','prompt_eval_count':111,'eval_count':12,
            'message':{'content':json.dumps(SPEC) if content is None else content}}


class OllamaStatsTests(unittest.TestCase):
    def call(self,response,**kwargs):
        opener=Fake(response)
        with patch('ollama.urllib.request.build_opener',return_value=opener):
            result=ollama.interpret_structured_with_stats('paper',page_count=1,**kwargs)
        return result,opener

    def test_success_metadata_no_extra_request_and_original_wrapper(self):
        result,opener=self.call(body(),timeout=42)
        self.assertEqual(result.spec,SPEC)
        self.assertEqual((result.stats.in_tokens,result.stats.output_tokens),(111,12))
        self.assertEqual(result.stats.stage,'completed')
        self.assertEqual(result.stats.system_prompt_sha256,hashlib.sha256(ollama.SYSTEM_PROMPT.encode()).hexdigest())
        self.assertEqual(result.stats.options,{'num_ctx':32768,'num_predict':4000,'temperature':0})
        self.assertTrue(math.isfinite(result.stats.latency_seconds))
        self.assertGreaterEqual(result.stats.latency_seconds,0)
        self.assertEqual(len(opener.requests),1); self.assertEqual(opener.requests[0][1],42)
        self.assertEqual(opener.requests[0][0].full_url,ollama.URL)
        with self.assertRaises(dataclasses.FrozenInstanceError): result.stats.stage='other'
        with patch('ollama.urllib.request.build_opener',return_value=Fake(body())):
            self.assertEqual(ollama.interpret_structured('paper',page_count=1),SPEC)

    def test_optional_output_count_does_not_invent_value(self):
        data=body(); del data['eval_count']
        result,_=self.call(data)
        self.assertIsNone(result.stats.output_tokens)
        self.assertEqual(result.stats.in_tokens,111)

    def test_incomplete_context_and_invalid_response_preserve_counts(self):
        cases=[({**body(),'done_reason':'length'},'incomplete',111,12),
               ({**body(),'prompt_eval_count':40000},'context_limit',40000,12),
               ({**body(),'message':None},'invalid_response',111,12),
               (b'not json','invalid_response',None,None)]
        for response,stage,expected_in,expected_out in cases:
            with self.subTest(stage=stage):
                with self.assertRaises(ollama.InterpretationError) as caught: self.call(response)
                err=caught.exception
                self.assertEqual((err.code,err.stats.stage),(stage,stage))
                self.assertEqual((err.stats.in_tokens,err.stats.output_tokens),(expected_in,expected_out))
                self.assertIsNone(err.__context__)

    def test_schema_failure_never_exposes_duplicate_key_or_model_response(self):
        content='{"SECRET_PAPER_VALUE":1,"SECRET_PAPER_VALUE":2}'
        with self.assertRaises(ollama.InterpretationError) as caught: self.call(body(content))
        err=caught.exception
        self.assertEqual(err.code,'schema_validation')
        self.assertNotIn('SECRET_PAPER_VALUE',str(err))
        self.assertNotIn('SECRET_PAPER_VALUE',repr(err.__dict__))
        self.assertIsNone(err.__context__)
        self.assertEqual((err.stats.in_tokens,err.stats.output_tokens),(111,12))

    def test_transport_is_sanitized_and_no_request_retry(self):
        fake=Fake(URLError('SECRET_PAPER_VALUE'))
        with patch('ollama.urllib.request.build_opener',return_value=fake):
            with self.assertRaises(ollama.InterpretationError) as caught:
                ollama.interpret_structured_with_stats('paper',page_count=1)
        self.assertEqual(caught.exception.code,'transport')
        self.assertNotIn('SECRET_PAPER_VALUE',str(caught.exception))
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(len(fake.requests),1)

    def test_timeout_is_bounded(self):
        for timeout in (0,601,True,float('nan')):
            with self.subTest(timeout=timeout),self.assertRaises(ollama.InterpretationError):
                ollama.interpret_structured_with_stats('paper',page_count=1,timeout=timeout)


if __name__=='__main__': unittest.main()
