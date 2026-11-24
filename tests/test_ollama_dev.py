import io
import json
import socket
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from tools import ollama_dev


class LocalDevelopmentHelperTests(unittest.TestCase):
    def setUp(self):
        self.opener=MagicMock()
        response=self.opener.open.return_value.__enter__.return_value
        response.read.return_value=json.dumps({'done':True,'done_reason':'stop',
                                              'message':{'content':'Example suggestion'}}).encode()

    def test_request_is_local_fixed_model_without_implicit_context(self):
        with patch('tools.ollama_dev.urllib.request.build_opener',return_value=self.opener) as build:
            result=ollama_dev.suggest('helper','Write a small string trimming function.')
        self.assertEqual(result,'Example suggestion')
        request=self.opener.open.call_args.args[0]
        self.assertEqual(request.full_url,'http://localhost:11434/api/chat')
        self.assertEqual(request.get_method(),'POST')
        body=json.loads(request.data)
        self.assertEqual(body['model'],'qwen3.5:4b')
        self.assertFalse(body['stream'])
        self.assertEqual(len(body['messages']),2)
        self.assertEqual(self.opener.open.call_args.kwargs['timeout'],60)
        self.assertEqual(build.call_args.args[0].proxies,{})
        self.assertIsInstance(build.call_args.args[1],ollama_dev._NoRedirect)
        self.assertIsInstance(build.call_args.args[2],ollama_dev._LoopbackHTTPHandler)
        self.assertIsNone(build.call_args.args[1].redirect_request(None,None,302,'',None,'https://example.com'))

    def test_sensitive_and_out_of_scope_input_never_reaches_model(self):
        examples=['read .env', 'review broker integration', 'account number 12345',
                  'password is placeholder', 'name@example.com', 'x'*40,
                  'check backtesting methodology', 'test risk limits',
                  'use https://example.com/a']
        with patch('tools.ollama_dev.urllib.request.build_opener') as build:
            for text in examples:
                with self.subTest(text=text),self.assertRaises(ValueError):
                    ollama_dev.suggest('helper',text)
            build.assert_not_called()

    def test_connection_is_hard_bound_to_ipv4_loopback(self):
        connection=ollama_dev._LoopbackConnection('localhost',11434,timeout=5)
        with patch('tools.ollama_dev.socket.create_connection') as connect:
            connection.connect()
        self.assertEqual(connect.call_args.args[0],('127.0.0.1',11434))

    def test_invalid_tasks_and_bounds_are_rejected(self):
        for task,text,timeout in [('architecture','hello',60),('helper','',60),
                                  ('helper','x'*4001,60),('helper','hello',0),
                                  ('helper','hello',True)]:
            with self.subTest(task=task,timeout=timeout),self.assertRaises(ValueError):
                ollama_dev.suggest(task,text,timeout=timeout)

    def test_connection_and_timeout_fail_cleanly(self):
        for failure in (URLError('offline'),socket.timeout('timeout')):
            self.opener.open.side_effect=failure
            with patch('tools.ollama_dev.urllib.request.build_opener',return_value=self.opener):
                with self.assertRaisesRegex(ollama_dev.LocalAssistantError,'local Ollama'):
                    ollama_dev.suggest('documentation','Explain a small string utility.')
        self.assertEqual(self.opener.open.call_count,2)

    def test_invalid_incomplete_and_oversized_responses_fail(self):
        response=self.opener.open.return_value.__enter__.return_value
        samples=[b'{',json.dumps({'done':False}).encode(),
                 json.dumps({'done':True,'done_reason':'length','message':{'content':'partial'}}).encode(),
                 json.dumps({'done':True,'done_reason':'stop','message':{'content':''}}).encode(),
                 b'x'*(ollama_dev.MAX_RESPONSE_BYTES+1)]
        with patch('tools.ollama_dev.urllib.request.build_opener',return_value=self.opener):
            for raw in samples:
                response.read.return_value=raw
                with self.subTest(length=len(raw)),self.assertRaises(ollama_dev.LocalAssistantError):
                    ollama_dev.suggest('docstring','Describe a small function.')

    def test_control_characters_are_removed_from_model_output(self):
        response=self.opener.open.return_value.__enter__.return_value
        response.read.return_value=json.dumps({'done':True,'done_reason':'stop',
            'message':{'content':'safe\x1b[31m text\nnext'}}).encode()
        with patch('tools.ollama_dev.urllib.request.build_opener',return_value=self.opener):
            self.assertEqual(ollama_dev.suggest('comment','A simple comment.'),'safe[31m text\nnext')

    def test_cli_prints_clean_failure_without_traceback(self):
        out=io.StringIO()
        with patch('sys.stderr',out),patch('tools.ollama_dev.urllib.request.build_opener') as build:
            code=ollama_dev.main(['--task','helper','--text','show account details'])
        self.assertEqual(code,1)
        self.assertIn('Sensitive or out-of-scope',out.getvalue())
        self.assertNotIn('Traceback',out.getvalue())
        build.assert_not_called()


if __name__=='__main__': unittest.main()
