from copy import deepcopy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import pymupdf
from backtest import sma_rules
from interpretation_handoff import prepare_handoff, propose_handoff, verify_handoff, verify_handoff_proposal
from strategy_spec import bind_strategy_spec


class InterpretationHandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'paper.pdf'
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72,72),'Untrusted paper with a trading idea.')
            pdf.new_page().insert_text((72,72),'Further research details.')
            pdf.save(self.path)
        self.spec={'schema_version':1,'title':'Example','claims':[
            {'topic':'Entry','status':'paper_claim','statement':'Original rule to verify.','pages':[1]},
            {'topic':'Costs','status':'unknown','statement':'Commission not specified.','pages':[]},
            {'topic':'Risk','status':'inference','statement':'Liquidity may matter.','pages':[2]}]}
        digest=hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.bound=bind_strategy_spec(self.spec,source_sha256=digest,page_count=2)

    def test_proposal_uses_complete_untrusted_context_and_preserves_unknowns(self):
        handoff=prepare_handoff(self.path,self.bound)
        self.assertEqual(handoff['unknowns'],[{'claim':2,'topic':'Costs','statement':'Commission not specified.','pages':[]}])
        proposer=Mock(return_value={'supported':True,'rules':sma_rules(2,3),'missing':[]})
        result=propose_handoff(handoff,proposer=proposer)
        prompt=proposer.call_args.args[0]
        self.assertIn('Commission not specified.',prompt)
        self.assertIn('Original rule to verify.',prompt)
        self.assertIn('Liquidity may matter.',prompt)
        self.assertIn('Do not silently discard material claims or unknowns',prompt)
        self.assertEqual(result['handoff'],handoff)
        self.assertEqual(len(handoff['bound_spec_sha256']),64)
        self.assertEqual(verify_handoff_proposal(result),result)
        self.assertIn('cannot decide',result['notice'])
        self.assertTrue(result['proposal']['supported'])

    def test_unsupported_proposal_and_missing_are_preserved(self):
        handoff=prepare_handoff(self.path,self.bound)
        proposer=Mock(return_value={'supported':False,'rules':None,'missing':['Market timing unavailable']})
        self.assertEqual(propose_handoff(handoff,proposer=proposer)['proposal']['missing'],['Market timing unavailable'])

    def test_unknown_or_malformed_rules_cannot_pass_as_supported(self):
        handoff=prepare_handoff(self.path,self.bound)
        variants=[{'supported':True,'rules':{'python':'print(1)'},'missing':[]},
                  {'supported':True,'rules':sma_rules(2,3),'missing':['unknown']},
                  {'supported':False,'rules':sma_rules(2,3),'missing':[]},
                  {'supported':1,'rules':None,'missing':[]}]
        for value in variants:
            with self.subTest(value=value),self.assertRaises(ValueError):
                propose_handoff(handoff,proposer=lambda _:value)

    def test_source_or_interpretation_change_fails_before_model(self):
        handoff=prepare_handoff(self.path,self.bound)
        changed=deepcopy(handoff);changed['bound_spec']['spec']['claims'][0]['statement']='Changed'
        proposer=Mock()
        with self.assertRaisesRegex(ValueError,'changed'):
            propose_handoff(changed,proposer=proposer)
        proposer.assert_not_called()
        with self.path.open('ab') as stream:stream.write(b'changed')
        with self.assertRaises(ValueError):verify_handoff(handoff)

    def test_source_change_during_model_returns_no_proposal(self):
        handoff=prepare_handoff(self.path,self.bound)
        def change(_text):
            with self.path.open('ab') as stream:stream.write(b'changed')
            return {'supported':False,'rules':None,'missing':['unknown']}
        with self.assertRaises(ValueError):propose_handoff(handoff,proposer=change)

    def test_result_changes_fail_before_separate_review(self):
        handoff=prepare_handoff(self.path,self.bound)
        result=propose_handoff(handoff,proposer=lambda _:{'supported':True,'rules':sma_rules(2,3),'missing':[]})
        changed=deepcopy(result);changed['proposal']['rules']['features'][0]['window']=1
        with self.assertRaisesRegex(ValueError,'Proposal changed'):
            verify_handoff_proposal(changed)
        changed=deepcopy(result);changed['handoff']['bound_spec']['spec']['claims'][0]['statement']='Different'
        with self.assertRaisesRegex(ValueError,'changed'):
            verify_handoff_proposal(changed)


if __name__=='__main__': unittest.main()
