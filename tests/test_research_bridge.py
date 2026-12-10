from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

import pymupdf
from backtest import sma_rules
from strategy_spec import bind_strategy_spec
import research_bridge as bridge


NOTES='I compared the source, described all unknowns, and reviewed these exact rules and assumptions.'
RULES={'features':[{'id':'price','kind':'close','window':None}],
       'entry':{'combine':'all','conditions':[{'left':'price','operator':'above','right':{'value':'10'}}]},
       'exit':{'combine':'all','conditions':[{'left':'price','operator':'below','right':{'value':'10'}}]}}


class ResearchBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.paper=self.root/'research.pdf'
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40,50),'Fictional daily price research. Unknown costs need human review.')
            pdf.save(self.paper)
        spec={'schema_version':1,'title':'Fictional research','claims':[
            {'topic':'Entry','status':'paper_claim','statement':'A condition requires review.','pages':[1]},
            {'topic':'Costs','status':'unknown','statement':'Costs are not established.','pages':[]}]}
        self.bound=bind_strategy_spec(spec,source_sha256=self.sha(self.paper),page_count=1)
        self.csv=self.root/'original.csv';self.later=self.root/'later.csv'
        self.write_csv(self.csv,'2026-01',[(10,11),(12,9),(11,12),(12,9)])
        self.write_csv(self.later,'2026-02',[(10,11),(10,12),(12,9),(13,11),(10,12),(12,9),(13,11),(10,12),(12,9),(13,9)])

    @staticmethod
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def write_csv(path,month,prices):
        with path.open('w',newline='',encoding='utf-8') as stream:
            writer=csv.writer(stream);writer.writerow(['date','open','high','low','close','volume'])
            for day,(opening,close) in enumerate(prices,1):
                writer.writerow([f'{month}-{day:02}',opening,max(opening,close),min(opening,close),close,100])

    def review(self):
        return bridge.review_research(self.paper,self.bound,notes=NOTES,confirmed=True,unknowns_reviewed=True)

    def candidate(self,proposal=None):
        proposer=Mock(return_value=proposal or {'supported':True,'rules':sma_rules(2,3),'missing':[]})
        result=bridge.generate_candidate(self.review(),proposer=proposer)
        self.assertEqual(proposer.call_count,1)
        self.assertIn('UNTRUSTED NOTES',proposer.call_args.args[0])
        self.assertIn('Costs are not established.',proposer.call_args.args[0])
        return result

    def run_candidate(self,candidate=None,**overrides):
        options={'rules':RULES,'notes':NOTES,'confirmed':True,'unknowns_reviewed':True,
                 'expected_csv_sha256':self.sha(self.csv),'starting_cash':'1000','fee_bps':0,'slippage_bps':0}
        options.update(overrides)
        return bridge.run_candidate_backtest(candidate or self.candidate(),self.csv,**options)

    def test_research_confirmation_and_unknown_review_are_separate_required_flags(self):
        for confirmed,unknowns in [(False,True),(1,True),(True,False),(True,1)]:
            with self.subTest(confirmed=confirmed,unknowns=unknowns),self.assertRaises(ValueError):
                bridge.review_research(self.paper,self.bound,notes=NOTES,confirmed=confirmed,unknowns_reviewed=unknowns)
        with self.assertRaises(ValueError):bridge.review_research(self.paper,self.bound,notes='too short',confirmed=True,unknowns_reviewed=True)
        result=self.review();self.assertEqual(result['handoff']['bound_spec'],self.bound)
        self.assertIn('not simulation',result['notice'])

    def test_saved_candidate_reopens_without_repeating_model_and_binds_current_pdf(self):
        candidate=self.candidate();path=bridge.save_candidate(candidate,self.root/'candidates')
        with patch('ollama_service.ensure_ready') as ready,patch('ollama.propose_rules') as proposer:
            self.assertEqual(bridge.load_candidate(path,paper=self.paper),candidate)
            ready.assert_not_called();proposer.assert_not_called()
        with self.assertRaises(ValueError):bridge.save_candidate(candidate,self.root/'candidates')
        changed=deepcopy(candidate);changed['review']['notes']='Changed review notes that must be rejected before further use.'
        with self.assertRaises(ValueError):bridge.verify_candidate(changed)
        self.paper.write_bytes(b'Changed source file')
        with self.assertRaises(ValueError):bridge.load_candidate(path)

    def test_default_generation_checks_local_service_then_uses_existing_proposer(self):
        review=self.review()
        with patch('ollama_service.ensure_ready') as ready, \
             patch('ollama.propose_rules',return_value={'supported':True,'rules':RULES,'missing':[]}) as propose:
            candidate=bridge.generate_candidate(review)
        ready.assert_called_once_with('qwen3.5:9b');propose.assert_called_once()
        self.assertEqual(candidate['proposal_result']['proposal']['rules'],RULES)

    def test_unsupported_candidate_is_durable_but_never_reaches_backtest(self):
        candidate=self.candidate({'supported':False,'rules':None,'missing':['Unsupported material rule.']})
        path=bridge.save_candidate(candidate,self.root/'candidates')
        self.assertFalse(bridge.load_candidate(path)['proposal_result']['proposal']['supported'])
        with patch('research_bridge.run_backtest') as simulate:
            with self.assertRaisesRegex(ValueError,'unsupported'):self.run_candidate(candidate)
            simulate.assert_not_called()

    def test_human_edited_final_rules_are_preserved_and_provenance_tampering_rejected(self):
        candidate=self.candidate();record=self.run_candidate(candidate)
        self.assertNotEqual(record['simulation']['rules'],candidate['proposal_result']['proposal']['rules'])
        self.assertEqual(record['simulation']['rules'],RULES)
        self.assertEqual(bridge.verify_candidate_backtest(record),record)
        self.assertEqual(record['interpretation_handoff'],candidate['proposal_result'])
        mutations=[lambda x:x['assumptions'].update(fee_bps=1),
                   lambda x:x.update(human_review_notes='Different notes that must not silently replace the final review.'),
                   lambda x:x['simulation']['rules']['entry']['conditions'][0]['right'].update(value='11'),
                   lambda x:x['ai_rule_proposal'].update(missing=['New missing rule']),
                   lambda x:x['structured_interpretation']['spec'].update(title='Changed interpretation'),
                   lambda x:x['structured_interpretation'].update(page_count=True)]
        for mutate in mutations:
            modified=deepcopy(record);mutate(modified)
            with self.subTest(mutation=mutate),self.assertRaises(ValueError):bridge.verify_candidate_backtest(modified)
        numeric_format=self.run_candidate(starting_cash='1e3')
        self.assertEqual(numeric_format['assumptions']['starting_cash_usd'],numeric_format['simulation']['starting_cash'])

    def test_source_changes_during_generation_or_backtest_discard_output(self):
        original_paper=self.paper.read_bytes()
        review=self.review()
        def change_paper(context):
            self.paper.write_bytes(b'Changed while generating')
            return {'supported':True,'rules':RULES,'missing':[]}
        with self.assertRaises(ValueError):bridge.generate_candidate(review,proposer=change_paper)
        # Restore the exact original source for a separate CSV-change race.
        self.paper.write_bytes(original_paper)
        candidate=self.candidate()
        original_analysis=bridge.analyze_backtest
        def change_csv(*args,**kwargs):
            result=original_analysis(*args,**kwargs)
            self.csv.write_text(self.csv.read_text()+'\n',encoding='utf-8')
            return result
        with patch('research_bridge.analyze_backtest',side_effect=change_csv):
            with self.assertRaisesRegex(ValueError,'inputs changed'):self.run_candidate(candidate)

    def test_json_files_are_exclusive_bounded_and_malformed_candidate_is_sanitized(self):
        path=self.root/'record.json'
        bridge.save_json_new(path,{'sample':'value'})
        original=path.read_bytes()
        with self.assertRaises(ValueError):bridge.save_json_new(path,{'sample':'replace'})
        self.assertEqual(path.read_bytes(),original)
        with self.assertRaises(ValueError):bridge.save_json_new(self.root/'large.json',{'sample':'too long'},max_bytes=1)
        path.write_text('{"PRIVATE_MARKER":1,"PRIVATE_MARKER":2}',encoding='utf-8')
        with self.assertRaises(ValueError) as caught:bridge.load_candidate(path)
        self.assertNotIn('PRIVATE_MARKER',str(caught.exception));self.assertIsNone(caught.exception.__context__)

    def test_candidate_backtest_connects_to_existing_validation_and_stopped_paper_session(self):
        from validation import create_plan,evaluate_plan
        import paper_pilot
        from tests.test_paper_pilot import FakeBroker
        record=self.run_candidate();run=self.root/'run.json';bridge.save_json_new(run,record)
        plan=create_plan(run,symbol='EXAMPLE',min_bars=2,min_roundtrips=1,max_drawdown='100')
        report=evaluate_plan(plan,self.later,same_instrument_source=True,prior_exposure='unknown')
        self.assertTrue(report['conditions_met'])
        report_path=self.root/'validation.json';bridge.save_json_new(report_path,report)
        broker=FakeBroker()
        limits={'max_position_shares':10,'max_order_shares':5,'max_order_notional':'1000','max_session_loss':'100'}
        with patch.object(paper_pilot,'_STATE_ROOT',self.root/'paper-state'):
            session=paper_pilot.connect(report_path,broker,limits)
            self.assertTrue(paper_pilot._journal(session).inspect()['session']['stopped'])
        self.assertEqual(broker.calls,[])


if __name__=='__main__':unittest.main()
