import json
import os
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError

import ollama
import ollama_service
from strategy_spec import strategy_json_schema


class LocalServiceTests(unittest.TestCase):
    def test_running_service_does_not_launch_or_mutate_environment(self):
        before=dict(os.environ)
        with patch('ollama_service._models',return_value=['qwen3.5:4b']), patch('ollama_service.subprocess.Popen') as launch:
            result=ollama_service.ensure_ready('qwen3.5:4b')
        self.assertFalse(result['started']); launch.assert_not_called()
        self.assertEqual(dict(os.environ),before)

    def test_start_uses_isolated_child_environment_and_waits_before_use(self):
        before=dict(os.environ)
        with patch('ollama_service._models',side_effect=[URLError('offline'),URLError('starting'),['qwen3.5:9b']]), \
             patch('ollama_service._executable',return_value='installed-ollama'), \
             patch('ollama_service.subprocess.Popen') as launch, patch('ollama_service.time.sleep'):
            self.assertTrue(ollama_service.ensure_ready('qwen3.5:9b')['started'])
        self.assertEqual(launch.call_args.args[0],['installed-ollama','serve'])
        self.assertEqual(launch.call_args.kwargs['env']['OLLAMA_HOST'],'127.0.0.1:11434')
        self.assertEqual(dict(os.environ),before)

    def test_missing_model_does_not_download_or_fallback(self):
        with patch('ollama_service._models',return_value=[]), patch('ollama_service.subprocess.Popen') as launch:
            with self.assertRaisesRegex(ValueError,'ollama pull qwen3.5:9b'):
                ollama_service.ensure_ready('qwen3.5:9b')
        launch.assert_not_called()

    def test_offline_and_timeout_are_explicit(self):
        with patch('ollama_service._models',side_effect=URLError('offline')):
            with self.assertRaisesRegex(ValueError,'not running'):
                ollama_service.ensure_ready('qwen3.5:4b',start=False)
        with patch('ollama_service._models',side_effect=URLError('offline')), \
             patch('ollama_service._executable',return_value='ollama'), patch('ollama_service.subprocess.Popen'), \
             patch('ollama_service.time.monotonic',side_effect=[0,3]):
            with self.assertRaisesRegex(ValueError,'not become ready'):
                ollama_service.ensure_ready('qwen3.5:4b',timeout=1)

    def test_model_and_schema_bounds(self):
        for model in ('cloud','qwen:latest',None):
            with self.assertRaises(ValueError): ollama_service.ensure_ready(model)
        schema=strategy_json_schema(2)
        claim=schema['properties']['claims']['items']['properties']
        self.assertEqual(claim['status']['enum'],['paper_claim','inference','unknown'])
        self.assertEqual(claim['pages']['items']['maximum'],2)
        self.assertFalse(schema['additionalProperties'])

    def test_structured_request_passes_schema_and_still_validates_response(self):
        opener=MagicMock(); response=opener.open.return_value.__enter__.return_value
        spec={'schema_version':1,'title':None,'claims':[{'topic':'Missing','status':'invalid','statement':'Unspecified.','pages':[]}]}
        response.read.return_value=json.dumps({'done':True,'done_reason':'stop','prompt_eval_count':100,'message':{'content':json.dumps(spec)}}).encode()
        with patch('ollama.urllib.request.build_opener',return_value=opener):
            with self.assertRaisesRegex(ValueError,'status'):
                ollama.interpret_structured('Fictional one-page note.',page_count=1)
        payload=json.loads(opener.open.call_args.args[0].data)
        self.assertEqual(payload['format'],strategy_json_schema(1))
        self.assertEqual(payload['options']['temperature'],0)


if __name__=='__main__':
    unittest.main()
