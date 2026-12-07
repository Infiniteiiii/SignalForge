from copy import deepcopy
from decimal import Decimal
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from backtest import run_backtest, sma_rules
from validation import create_plan, evaluate_plan, load_validation, format_validation, _exact_drawdown


RULES = {
    'features': [{'id': 'price', 'kind': 'close', 'window': None}],
    'entry': {'combine': 'all', 'conditions': [{'left': 'price', 'operator': 'above', 'right': {'value': '10'}}]},
    'exit': {'combine': 'all', 'conditions': [{'left': 'price', 'operator': 'below', 'right': {'value': '10'}}]},
}


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.original = folder / 'original.csv'; self.later = folder / 'later.csv'
        self.paper = folder / 'paper.pdf'; self.run = folder / 'original.json'
        self.paper.write_bytes(b'Synthetic source hash fixture only.')
        self.write_csv(self.original, '2026-01', [(10, 11), (12, 9), (11, 12), (12, 9)])
        self.write_csv(self.later, '2026-02', [(10, 11), (10, 12), (12, 9), (13, 11), (10, 12),
                                             (12, 9), (13, 11), (10, 12), (12, 9), (13, 9)])
        self.save_original()

    def write_csv(self, path, month, prices):
        with path.open('w', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream); writer.writerow(['date', 'open', 'high', 'low', 'close', 'volume'])
            for day, (open_, close) in enumerate(prices, 1):
                writer.writerow([f'{month}-{day:02}', open_, max(open_, close), min(open_, close), close, 100])

    def save_original(self, rules=None):
        simulation = run_backtest(self.original, rules or RULES, starting_cash='1000', fee_bps=0, slippage_bps=0)
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        self.record = {'format_version': 1, 'kind': 'historical_research_simulation',
                       'paper': {'path': str(self.paper), 'sha256': sha(self.paper)},
                       'csv': {'path': str(self.original), 'sha256': sha(self.original)},
                       'human_review_notes': 'Synthetic review notes for checking the validation workflow.',
                       'assumptions': {'starting_cash_usd': '1000', 'fee_bps': 0, 'slippage_bps': 0},
                       'simulation': simulation}
        self.run.write_text(json.dumps(self.record), encoding='utf-8')

    def plan(self, **kwargs):
        inputs = {'symbol': 'EXAMPLE', 'min_bars': 2, 'min_roundtrips': 1, 'max_drawdown': '100'}
        inputs.update(kwargs)
        return create_plan(self.run, **inputs)

    def evaluate(self, plan=None, **kwargs):
        inputs = {'same_instrument_source': True, 'prior_exposure': 'unknown'}
        inputs.update(kwargs)
        return evaluate_plan(plan or self.plan(), self.later, **inputs)

    def test_frozen_rules_costs_and_separate_flat_accounting(self):
        plan = self.plan(); report = self.evaluate(plan)
        expected = run_backtest(self.later, RULES, starting_cash='1000', fee_bps=0, slippage_bps=0)
        self.assertEqual(report['simulation'], expected)
        self.assertEqual(report['simulation']['equity'][0]['shares'], 0)
        self.assertEqual(report['eligible_bars'], 9)
        self.assertEqual(report['completed_roundtrips'], 3)
        self.assertTrue(report['conditions_met'])
        self.assertEqual(report['plan'], plan)
        self.assertIn('USER CONDITIONS MET', format_validation(report))
        self.assertIn('not independently verified', format_validation(report))

    def test_overlap_or_same_original_data_cannot_be_used(self):
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, 'strictly after'):
            evaluate_plan(plan, self.original, same_instrument_source=True, prior_exposure='not_seen')
        self.write_csv(self.later, '2026-01', [(10, 11)] * 10)
        with self.assertRaisesRegex(ValueError, 'strictly after'):
            self.evaluate(plan)

    def test_plan_edits_and_changed_original_inputs_fail(self):
        plan = self.plan()
        changed = deepcopy(plan); changed['criteria']['min_roundtrips'] = 2
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            self.evaluate(changed)
        self.paper.write_bytes(b'Changed source.')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.evaluate(plan)

    def test_original_run_rewrite_after_freeze_is_rejected(self):
        plan = self.plan()
        self.run.write_text(json.dumps(self.record, indent=2), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'original backtest'):
            self.evaluate(plan)

    def test_unknown_seen_data_and_instrument_attestations_are_explicit(self):
        for prior in ('unknown', 'already_seen', 'not_seen'):
            with self.subTest(prior=prior):
                report = self.evaluate(prior_exposure=prior)
                self.assertEqual(report['later_data']['prior_exposure'], prior)
                self.assertIn('not independently verified', format_validation(report))
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            self.evaluate(same_instrument_source=False)
        with self.assertRaises(ValueError):
            self.evaluate(prior_exposure='verified_unseen')

    def test_low_evidence_and_cold_warmup_do_not_pass(self):
        report = self.evaluate(self.plan(min_bars=60, min_roundtrips=5))
        self.assertFalse(report['checks']['enough_eligible_bars'])
        self.assertFalse(report['checks']['enough_completed_roundtrips'])
        self.assertFalse(report['conditions_met'])
        self.save_original(sma_rules(2, 20))
        report = self.evaluate()
        self.assertEqual(report['eligible_bars'], 0)
        self.assertEqual(report['completed_roundtrips'], 0)
        self.assertFalse(report['checks']['positive_base_net_profit'])

    def test_rounding_cannot_make_just_over_limit_drawdown_pass(self):
        ledger = {'starting_cash': '1000', 'equity': [{'equity': '1000.00'}, {'equity': '899.96'}]}
        self.assertEqual(_exact_drawdown(ledger), Decimal('10.00400'))
        with patch('validation._exact_drawdown', return_value=Decimal('10.004')):
            report = self.evaluate(self.plan(max_drawdown='10'))
        self.assertFalse(report['checks']['base_drawdown_within_limit'])
        self.assertFalse(report['checks']['higher_cost_drawdown_within_limit'])
        self.assertFalse(report['conditions_met'])

    def test_unavailable_higher_cost_scenario_cannot_pass(self):
        self.write_csv(self.later, '2026-02', [('0.02', '0.02'), ('0.01', '0.01'), ('0.01', '0.01')])
        rules = deepcopy(RULES)
        rules['entry']['conditions'][0]['right']['value'] = '0.015'
        rules['exit']['conditions'][0]['right']['value'] = '0.015'
        self.save_original(rules)
        report = self.evaluate()
        self.assertFalse(report['checks']['higher_cost_assessable'])
        self.assertFalse(report['conditions_met'])

    def test_cost_caps_do_not_count_as_a_stricter_scenario(self):
        self.record['assumptions']['fee_bps'] = 1000
        self.record['assumptions']['slippage_bps'] = 1000
        self.record['simulation'] = run_backtest(self.original, RULES, starting_cash='1000', fee_bps=1000, slippage_bps=1000)
        self.run.write_text(json.dumps(self.record), encoding='utf-8')
        report = self.evaluate()
        self.assertTrue(report['analysis']['higher_cost']['same_as_base'])
        self.assertFalse(report['checks']['higher_cost_assessable'])
        self.assertFalse(report['conditions_met'])

    def test_later_or_original_mutation_during_run_discards_report(self):
        from validation import analyze_backtest_with_scenarios as real_analysis
        plan = self.plan()
        def change_data(*args, **kwargs):
            result = real_analysis(*args, **kwargs)
            self.later.write_text(self.later.read_text() + '\n', encoding='utf-8')
            return result
        with patch('validation.analyze_backtest_with_scenarios', side_effect=change_data):
            with self.assertRaisesRegex(ValueError, 'later data changed'):
                self.evaluate(plan)
        def change_source(*args, **kwargs):
            result = real_analysis(*args, **kwargs)
            self.run.write_text(self.run.read_text() + '\n', encoding='utf-8')
            return result
        with patch('validation.analyze_backtest_with_scenarios', side_effect=change_source):
            with self.assertRaisesRegex(ValueError, 'original run'):
                self.evaluate(plan)

    def test_report_reopens_and_edits_to_results_are_rejected(self):
        report = self.evaluate(); path = Path(self.temp.name) / 'validation.json'
        path.write_text(json.dumps(report), encoding='utf-8')
        self.assertEqual(load_validation(path), report)
        changed = deepcopy(report); changed['checks']['positive_base_net_profit'] = False
        path.write_text(json.dumps(changed), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'does not reproduce'):
            load_validation(path)
        path.write_text(json.dumps(report), encoding='utf-8')
        self.later.write_text(self.later.read_text() + '\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'does not reproduce'):
            load_validation(path)

    def test_saved_prose_is_not_trusted_or_compared_as_measurement(self):
        report = self.evaluate(); path = Path(self.temp.name) / 'validation.json'
        changed = deepcopy(report); changed['notice'] = 'Untrusted saved statement.'
        changed['analysis']['notice'] = 'Old wording.'
        path.write_text(json.dumps(changed), encoding='utf-8')
        self.assertEqual(load_validation(path), report)

    def test_bad_criteria_and_duplicate_json_fail(self):
        for inputs in ({'min_bars': True}, {'min_bars': 1}, {'min_roundtrips': 0},
                       {'max_drawdown': 'NaN'}, {'max_drawdown': '100.01'}, {'max_drawdown': '0.001'}):
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                self.plan(**inputs)
        path = Path(self.temp.name) / 'invalid.json'; path.write_text('{"kind":1,"kind":2}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            load_validation(path)

    def test_app_displays_report_without_approving_trading(self):
        from app import ResearchApp
        app = ResearchApp.__new__(ResearchApp); app.busy = False
        app.status = Mock(); app.show_text = Mock(); app.validation_report = self.evaluate()
        app.view_validation_report()
        self.assertIn('No trading approval', app.show_text.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
