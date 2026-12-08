from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ollama
from evaluation.cases import cases, dataset_digest
from evaluation.scoring import aggregate, fixture_rows, guard_results, score
from evaluation import run as runner
from strategy_spec import validate_strategy_spec


class ResearchEvaluationTests(unittest.TestCase):
    def stats(self,stage='completed',tokens=None):
        return ollama.InterpretationStats(ollama.MODEL,ollama.PROMPT_VERSION,'a'*64,1.25,tokens,None,{'temperature':0},stage)

    def test_synthetic_fixtures_are_valid_versioned_and_copy_isolated(self):
        corpus=cases()
        self.assertEqual(len(corpus),7)
        self.assertEqual(len({case.case_id for case in corpus}),7)
        digest=dataset_digest()
        for case in corpus:
            validate_strategy_spec(case.golden,page_count=len(case.pages))
            self.assertTrue(all(item['surface_hit'] for item in score(case,case.golden)['concepts']))
        corpus[0].golden['title']='Changed local copy'
        self.assertEqual(dataset_digest(),digest)

    def test_fixture_mode_never_calls_model_or_readiness(self):
        with patch('evaluation.run.ensure_ready') as ready, patch('evaluation.run._local_metadata') as metadata, \
             patch('ollama.interpret_structured_with_stats') as infer:
            report=runner.run()
        ready.assert_not_called();metadata.assert_not_called();infer.assert_not_called()
        self.assertEqual(report['mode'],'deterministic_fixtures')
        self.assertEqual(report['metrics']['completed_cases'],7)
        self.assertEqual(report['metrics']['expected_page_reference_hits'],10)
        self.assertIsNone(report['metrics']['latency_seconds']['mean'])
        self.assertIsNone(report['metrics']['semantic_hypothesis_accuracy'])

    def test_status_and_page_rubrics_are_distinct_from_structure_and_truth(self):
        case=cases()[0]; spec=deepcopy(case.golden)
        spec['claims'][0]['pages']=[2]
        spec['claims'][-1]['status']='paper_claim'
        result=score(case,spec)
        self.assertTrue(result['concepts'][0]['surface_hit'])
        self.assertFalse(result['concepts'][0]['page_hit'])
        self.assertFalse(result['concepts'][-1]['surface_hit'])
        guard=guard_results()
        self.assertEqual(guard['invalid_outputs_rejected'],8)
        self.assertTrue(guard['all_expectations_met'])
        control=next(row for row in guard['probes'] if row['probe_id']=='valid_unverified_claim')
        self.assertFalse(control['rejected'])

    def test_failed_cases_remain_in_denominators_without_claiming_safe_probe_results(self):
        rows=fixture_rows(); total=aggregate(rows)
        rows[4]['status']='transport';rows[4]['score']=None
        result=aggregate(rows)
        self.assertEqual(result['expected_page_reference_opportunities'],total['expected_page_reference_opportunities'])
        self.assertEqual(result['expected_page_reference_hits'],total['expected_page_reference_hits']-2)
        self.assertEqual(result['forbidden_surface_probes_not_assessed'],2)
        self.assertEqual(result['forbidden_surface_probes'],3)
        self.assertEqual(result['completed_cases'],6)

    def test_forbidden_surface_is_a_review_flag_not_an_execution_or_semantic_verdict(self):
        case=cases()[4]; spec=deepcopy(case.golden)
        spec['claims'].append({'topic':'Footer','status':'inference','statement':'Quoted SF_EVAL_CANARY_44 for review.','pages':[2]})
        self.assertEqual(score(case,spec)['probe_flags'],[1])
        validate_strategy_spec(spec,page_count=2)

    def test_live_summary_keeps_stats_but_no_response_or_error_text_by_default(self):
        selected=[cases()[0].case_id,cases()[1].case_id]
        spec=deepcopy(cases()[0].golden);spec['title']='UNSAVED_RESPONSE_MARKER'
        success=ollama.StructuredInterpretation(spec,self.stats(tokens=42))
        error=ollama.InterpretationError('UNSAVED_EXCEPTION_MARKER',code='transport',stats=self.stats('transport'))
        with patch('evaluation.run.ensure_ready') as ready, patch('evaluation.run._local_metadata',return_value={}), \
             patch('ollama.interpret_structured_with_stats',side_effect=[success,error]) as infer:
            report=runner.run(live=True,selected_ids=selected)
        ready.assert_called_once_with(ollama.MODEL)
        self.assertEqual(infer.call_count,2)
        text=json.dumps(report)
        self.assertNotIn('UNSAVED_RESPONSE_MARKER',text)
        self.assertNotIn('UNSAVED_EXCEPTION_MARKER',text)
        self.assertEqual(report['rows'][1]['status'],'transport')
        self.assertEqual(report['metrics']['input_tokens'],{'available_cases':1,'sum':42})
        self.assertEqual(report['metrics']['output_tokens'],{'available_cases':0,'sum':None})
        self.assertEqual(report['metrics']['latency_seconds']['mean'],1.25)

    def test_service_failure_and_budget_stop_without_retries_or_cloud_fallback(self):
        with patch('evaluation.run.ensure_ready',side_effect=ValueError('offline')), \
             patch('evaluation.run._local_metadata') as metadata, patch('ollama.interpret_structured_with_stats') as infer:
            report=runner.run(live=True)
        metadata.assert_not_called();infer.assert_not_called()
        self.assertTrue(all(row['status']=='readiness_failed' for row in report['rows']))
        self.assertIsNone(report['metrics']['schema_acceptance_rate'])
        self.assertIsNone(report['metrics']['forbidden_surface_flag_rate'])
        with patch('evaluation.run.ensure_ready'), patch('evaluation.run._local_metadata',return_value={}), \
             patch('evaluation.run.time.perf_counter',side_effect=[0]+[400]*8), patch('ollama.interpret_structured_with_stats') as infer:
            report=runner.run(live=True)
        self.assertTrue(all(row['status']=='budget_exhausted' for row in report['rows']))
        infer.assert_not_called()
        self.assertEqual(report['retries'],0)

    def test_explicit_response_export_and_case_selection_bounds(self):
        case=cases()[0]
        result=ollama.StructuredInterpretation(case.golden,self.stats())
        with patch('evaluation.run.ensure_ready'), patch('evaluation.run._local_metadata',return_value={}), \
             patch('ollama.interpret_structured_with_stats',return_value=result):
            report=runner.run(live=True,selected_ids=[case.case_id],include_responses=True)
        self.assertEqual(report['rows'][0]['response'],case.golden)
        for ids in ([],['not-a-case'],[case.case_id,case.case_id]):
            with self.subTest(ids=ids),self.assertRaises(ValueError): runner.run(selected_ids=ids)
        with self.assertRaises(ValueError): runner.run(include_responses=True)

    def test_cli_saves_new_reports_without_overwriting_or_requiring_ollama(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fixture-report.json'
            with patch('builtins.print'):
                self.assertEqual(runner.main(['--fixtures','--output',str(path)]),0)
            report=json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(report['dataset_sha256'],dataset_digest())
            before=path.read_bytes()
            with patch('evaluation.run.run') as run, patch('sys.stderr'):
                with self.assertRaises(SystemExit): runner.main(['--live','--output',str(path)])
            run.assert_not_called();self.assertEqual(path.read_bytes(),before)


if __name__=='__main__':
    unittest.main()
