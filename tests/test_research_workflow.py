from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pymupdf
import ollama
import research_workflow as flow
from research_retrieval import RetrievedContext,render_context
from research_state import load_checkpoint

SPEC={'schema_version':1,'title':'Fictional research','claims':[
    {'topic':'Hypothesis','status':'paper_claim','statement':'A fictional observation.','pages':[1]},
    {'topic':'Costs','status':'unknown','statement':'Not established in selected excerpts.','pages':[]}]}


class ResearchWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.pdf=self.root/'paper.pdf';self.runs=self.root/'runs'
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40,50),'Fictional research; verify all conclusions.')
            pdf.new_page().insert_text((40,50),'Unspecified timing and costs.')
            pdf.save(self.pdf)
        def context(source,**kwargs):
            return RetrievedContext(render_context(source,source.chunks),source.chunks,
                len(source.chunks),source.page_count,flow.EMBEDDING_MODEL,'a'*64,False)
        self.retrieval=patch('research_workflow.retrieve_context',side_effect=context).start()
        self.ready=patch('research_workflow.ensure_ready').start()
        self.digest=patch('research_workflow.model_digest',side_effect=lambda model:'a'*64 if model==flow.EMBEDDING_MODEL else 'b'*64).start()
        self.infer=patch('ollama.interpret_retrieved_with_stats',return_value=SimpleNamespace(spec=SPEC,stats=None)).start()
        self.addCleanup(patch.stopall)

    def test_complete_graph_stops_at_review_and_reopens_without_calls(self):
        progress=[]
        result=flow.start_research(self.pdf,checkpoint_dir=self.runs,progress=progress.append)
        state,_=load_checkpoint(result.checkpoint_path)
        self.assertEqual(state.status,'awaiting_review')
        self.assertEqual(state.attempts,{'parse':1,'retrieve':1,'interpret':1})
        self.assertEqual(result.bound_spec['spec'],SPEC)
        self.assertEqual(progress[-1].stage,'review')
        self.assertIn('Retrieval can omit',result.bound_spec['notice'])
        self.assertNotIn('approved',type(state).model_fields)
        self.retrieval.reset_mock();self.ready.reset_mock();self.digest.reset_mock();self.infer.reset_mock()
        resumed=flow.resume_research(self.pdf,result.checkpoint_path)
        self.assertEqual(resumed.bound_spec,result.bound_spec)
        for mock in (self.retrieval,self.ready,self.digest,self.infer):mock.assert_not_called()

    def test_failed_interpretation_resumes_from_excerpts_without_retrieval(self):
        self.infer.side_effect=ValueError('PRIVATE RESPONSE TEXT')
        with self.assertRaises(flow.ResearchWorkflowStopped) as stopped:
            flow.start_research(self.pdf,checkpoint_dir=self.runs)
        path=stopped.exception.checkpoint_path
        self.assertNotIn('PRIVATE RESPONSE',str(stopped.exception))
        self.assertNotIn('PRIVATE RESPONSE',path.read_text())
        state,_=load_checkpoint(path)
        self.assertEqual((state.stage,state.status),('interpret','stopped'))
        self.retrieval.reset_mock();self.infer.side_effect=None
        result=flow.resume_research(self.pdf,path)
        self.retrieval.assert_not_called()
        state,_=load_checkpoint(path)
        self.assertEqual(state.attempts,{'parse':1,'retrieve':1,'interpret':2})
        self.assertEqual(result.status,'awaiting_review')

    def test_manual_attempts_are_bounded_without_automatic_retry(self):
        self.infer.side_effect=ValueError('invalid')
        with self.assertRaises(flow.ResearchWorkflowStopped) as stopped:
            flow.start_research(self.pdf,checkpoint_dir=self.runs)
        path=stopped.exception.checkpoint_path
        for _ in range(2):
            with self.assertRaises(flow.ResearchWorkflowStopped):flow.resume_research(self.pdf,path)
        self.assertEqual(self.infer.call_count,3)
        with self.assertRaisesRegex(flow.ResearchWorkflowStopped,'three attempts'):
            flow.resume_research(self.pdf,path)
        self.assertEqual(self.infer.call_count,3)

    def test_changed_pdf_or_pipeline_is_rejected_before_model(self):
        result=flow.start_research(self.pdf,checkpoint_dir=self.runs)
        self.infer.reset_mock()
        with patch('research_workflow.pipeline_fingerprint',return_value='c'*64):
            with self.assertRaisesRegex(ValueError,'software changed'):
                flow.resume_research(self.pdf,result.checkpoint_path)
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40,50),'Changed paper')
            pdf.save(self.pdf)
        with self.assertRaisesRegex(ValueError,'PDF differs'):
            flow.resume_research(self.pdf,result.checkpoint_path)
        self.infer.assert_not_called()

    def test_changed_model_and_invalid_description_cannot_reach_review(self):
        self.infer.side_effect=ValueError('initial failure')
        with self.assertRaises(flow.ResearchWorkflowStopped) as stopped:
            flow.start_research(self.pdf,checkpoint_dir=self.runs)
        path=stopped.exception.checkpoint_path
        self.infer.reset_mock();self.infer.side_effect=None
        self.digest.side_effect=lambda model:'a'*64 if model==flow.EMBEDDING_MODEL else 'c'*64
        with self.assertRaises(flow.ResearchWorkflowStopped):flow.resume_research(self.pdf,path)
        self.infer.assert_not_called()
        self.digest.side_effect=lambda model:'a'*64 if model==flow.EMBEDDING_MODEL else 'b'*64
        self.infer.return_value=SimpleNamespace(spec={**SPEC,'claims':[{'topic':'x','status':'approved','statement':'secret','pages':[1]}]})
        with self.assertRaises(flow.ResearchWorkflowStopped):flow.resume_research(self.pdf,path)
        state,_=load_checkpoint(path)
        self.assertIsNone(state.bound_spec)

    def test_pdf_change_during_model_keeps_stopped_checkpoint(self):
        def change(*args,**kwargs):
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((40,50),'Changed during request')
                pdf.save(self.pdf)
            return SimpleNamespace(spec=SPEC)
        self.infer.side_effect=change
        with self.assertRaises(flow.ResearchWorkflowStopped) as stopped:
            flow.start_research(self.pdf,checkpoint_dir=self.runs)
        state,_=load_checkpoint(stopped.exception.checkpoint_path)
        self.assertEqual(state.status,'stopped');self.assertIsNone(state.bound_spec)

    def test_scoped_trace_off_preserves_environment_and_outer_context(self):
        import os
        from langsmith import tracing_context
        from langsmith.run_helpers import get_tracing_context
        seen=[]
        def infer(*args,**kwargs):
            seen.append(get_tracing_context()['enabled'])
            return SimpleNamespace(spec=SPEC)
        self.infer.side_effect=infer
        before=dict(os.environ)
        with tracing_context(enabled=True):
            with patch('requests.sessions.Session.request',side_effect=AssertionError('Unexpected cloud request')):
                flow.start_research(self.pdf,checkpoint_dir=self.runs)
            self.assertTrue(get_tracing_context()['enabled'])
        self.assertEqual(seen,[False]);self.assertEqual(dict(os.environ),before)

    def test_interrupted_running_stage_can_resume_and_lock_prevents_overlap(self):
        from research_state import save_checkpoint,validate_checkpoint
        self.infer.side_effect=ValueError('temporary failure')
        with self.assertRaises(flow.ResearchWorkflowStopped) as stopped:
            flow.start_research(self.pdf,checkpoint_dir=self.runs)
        path=stopped.exception.checkpoint_path
        state,checksum=load_checkpoint(path)
        interrupted=validate_checkpoint({**state.model_dump(),'status':'running','error_code':None})
        save_checkpoint(path,interrupted,expected_sha256=checksum)
        with flow._exclusive(path):
            with self.assertRaisesRegex(ValueError,'already running'):flow.resume_research(self.pdf,path)
        self.infer.side_effect=None
        result=flow.resume_research(self.pdf,path)
        self.assertEqual(result.status,'awaiting_review')
        self.assertEqual(load_checkpoint(path)[0].attempts['interpret'],2)


if __name__=='__main__':unittest.main()
