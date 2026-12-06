from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backtest import run_backtest, sma_rules
from backtest_analysis import analyze_backtest, format_analysis, _period
from saved_run import load_run


def threshold_rules(entry='0', exit='0'):
    return {
        'features': [{'id': 'price', 'kind': 'close', 'window': None}],
        'entry': {'combine': 'all', 'conditions': [{'left': 'price', 'operator': 'above', 'right': {'value': entry}}]},
        'exit': {'combine': 'all', 'conditions': [{'left': 'price', 'operator': 'below', 'right': {'value': exit}}]},
    }


class BacktestAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.csv = Path(self.temp.name) / 'prices.csv'
        self.paper = Path(self.temp.name) / 'paper.pdf'
        self.paper.write_bytes(b'Synthetic source for saved-result hash tests only.')
        self.write_prices([10, 10, 11, 12, 13, 14, 15, 12, 13, 14])

    def write_prices(self, prices):
        with self.csv.open('w', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            writer.writerow(['date', 'open', 'high', 'low', 'close', 'volume'])
            for day, price in enumerate(prices, 1):
                writer.writerow([f'2026-01-{day:02}', price, price, price, price, 100])

    def run_analysis(self, rules=None, fee=0, slip=0):
        simulation = run_backtest(self.csv, rules or threshold_rules(), starting_cash='1000', fee_bps=fee, slippage_bps=slip)
        return simulation, analyze_backtest(self.csv, simulation, fee_bps=fee, slippage_bps=slip)

    def test_identical_strategy_matches_benchmark_and_holds_across_split(self):
        simulation, analysis = self.run_analysis()
        self.assertEqual(analysis['split_date'], '2026-01-08')
        full, earlier, later = analysis['periods']
        for period in analysis['periods']:
            self.assertEqual(period['strategy'], period['buy_and_hold'])
            self.assertEqual(period['difference_percentage_points'], '0.00')
        self.assertEqual(full['strategy']['return_percent'], '40.00')
        self.assertEqual(earlier['strategy']['ending_equity'], later['strategy']['starting_equity'])
        self.assertEqual(later['strategy']['starting_equity'], '1500.00')
        self.assertEqual(later['strategy']['return_percent'], '-6.67')
        self.assertEqual(later['strategy']['max_drawdown_percent'], '20.00')
        self.assertEqual(later['strategy']['fills'], 0)
        self.assertEqual(later['strategy']['ending_shares'], 100)
        self.assertEqual(simulation['fills'][0]['execution_date'], '2026-01-02')

    def test_no_trades_and_unavailable_warmup_are_not_reported_as_success(self):
        _, analysis = self.run_analysis(threshold_rules('10000'))
        self.assertEqual(analysis['periods'][0]['strategy']['return_percent'], '0.00')
        self.assertEqual(analysis['periods'][0]['strategy']['fills'], 0)
        self.assertEqual(analysis['periods'][0]['buy_and_hold']['fills'], 1)
        _, cold = self.run_analysis(sma_rules(3, 20))
        self.assertEqual(cold['warmup_bars'], 19)
        self.assertEqual(cold['periods'][0]['strategy']['fills'], 0)
        self.assertIn('entirely flat', format_analysis(cold))

    def test_costs_apply_to_both_runs_and_stress_is_explicit(self):
        simulation, analysis = self.run_analysis(fee=10, slip=10)
        self.assertEqual(analysis['periods'][0]['strategy'], analysis['periods'][0]['buy_and_hold'])
        self.assertEqual(analysis['higher_cost']['fee_bps'], 15)
        self.assertEqual(analysis['higher_cost']['slippage_bps'], 15)
        expected = run_backtest(self.csv, simulation['rules'], starting_cash='1000', fee_bps=15, slippage_bps=15)
        self.assertEqual(analysis['higher_cost']['strategy']['ending_equity'], expected['ending_equity'])
        self.assertNotEqual(analysis['periods'][0]['strategy']['fees'], '0')
        _, capped = self.run_analysis(fee=1000, slip=1000)
        self.assertTrue(capped['higher_cost']['same_as_base'])

    def test_short_sample_and_zero_starting_equity_have_clear_output(self):
        self.write_prices([10, 11])
        _, analysis = self.run_analysis()
        self.assertIsNone(analysis['split_date'])
        self.assertEqual(len(analysis['periods']), 1)
        self.assertIn('at least four', format_analysis(analysis))
        zero = {'starting_cash': '1.00', 'equity': [
            {'date': '2026-01-01', 'equity': '0.00', 'shares': 1},
            {'date': '2026-01-02', 'equity': '1.00', 'shares': 1}], 'fills': []}
        self.assertIsNone(_period(zero, 1, 2)['return_percent'])

    def test_future_changes_do_not_affect_earlier_period(self):
        _, before = self.run_analysis(sma_rules(2, 3))
        self.write_prices([10, 10, 11, 12, 13, 14, 15, 30, 31, 32])
        _, after = self.run_analysis(sma_rules(2, 3))
        self.assertEqual(before['periods'][1], after['periods'][1])
        self.assertNotEqual(before['periods'][2], after['periods'][2])

    def test_source_change_before_or_during_comparison_discards_report(self):
        simulation, _ = self.run_analysis()
        self.csv.write_text(self.csv.read_text() + '\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'CSV changed'):
            analyze_backtest(self.csv, simulation, fee_bps=0, slippage_bps=0)
        self.write_prices([10, 10, 11, 12, 13, 14, 15, 12, 13, 14])
        real_run = run_backtest
        def changing(*args, **kwargs):
            result = real_run(*args, **kwargs)
            self.csv.write_text(self.csv.read_text() + '\n', encoding='utf-8')
            return result
        with patch('backtest_analysis.run_backtest', side_effect=changing):
            with self.assertRaisesRegex(ValueError, 'changed|match'):
                analyze_backtest(self.csv, simulation, fee_bps=0, slippage_bps=0)

    def record(self):
        simulation, analysis = self.run_analysis()
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        return {'format_version': 1, 'kind': 'historical_research_simulation',
                'paper': {'path': str(self.paper), 'sha256': sha(self.paper)},
                'csv': {'path': str(self.csv), 'sha256': sha(self.csv)},
                'human_review_notes': 'Synthetic notes for checking saved simulation reproducibility.',
                'assumptions': {'starting_cash_usd': '1000', 'fee_bps': 0, 'slippage_bps': 0},
                'simulation': simulation, 'analysis': analysis}

    def test_saved_analysis_reproduces_and_legacy_result_still_opens(self):
        path = Path(self.temp.name) / 'run.json'
        record = self.record()
        path.write_text(json.dumps(record), encoding='utf-8')
        self.assertEqual(load_run(path)['record'], record)
        del record['analysis']
        path.write_text(json.dumps(record), encoding='utf-8')
        self.assertEqual(load_run(path)['record'], record)

    def test_saved_analysis_edits_are_rejected(self):
        path = Path(self.temp.name) / 'run.json'
        record = self.record()
        changed = deepcopy(record)
        changed['analysis']['periods'][0]['strategy']['return_percent'] = '999.00'
        path.write_text(json.dumps(changed), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'analysis does not reproduce'):
            load_run(path)

    def test_invalid_costs_are_rejected(self):
        simulation, _ = self.run_analysis()
        for value in (True, -1, 1001, '1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                analyze_backtest(self.csv, simulation, fee_bps=value, slippage_bps=0)

    def test_impossible_stress_fill_retains_base_result(self):
        self.csv.write_text('date,open,high,low,close,volume\n'
                            '2025-01-02,0.02,0.02,0.01,0.02,100\n'
                            '2025-01-03,0.01,0.02,0.01,0.01,100\n'
                            '2025-01-06,0.01,0.02,0.01,0.01,100\n', encoding='utf-8')
        simulation, analysis = self.run_analysis(threshold_rules('0.015', '0.015'))
        self.assertEqual(len(simulation['fills']), 2)
        self.assertIsNone(analysis['higher_cost']['strategy'])
        self.assertIn('nonpositive', analysis['higher_cost']['unavailable_reason'])
        self.assertIn('base result is retained', format_analysis(analysis))

    def test_saved_prose_is_refreshed_but_numeric_types_must_match(self):
        path = Path(self.temp.name) / 'run.json'
        record = self.record()
        changed = deepcopy(record)
        changed['analysis']['notice'] = 'Old explanation.'
        changed['analysis']['periods'][0]['label'] = 'Old title.'
        changed['analysis']['split_method'] = 'Old prose.'
        path.write_text(json.dumps(changed), encoding='utf-8')
        self.assertEqual(load_run(path)['record'], record)
        changed['analysis']['higher_cost']['same_as_base'] = 0
        path.write_text(json.dumps(changed), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'analysis does not reproduce'):
            load_run(path)

    def test_result_screen_includes_analysis_without_new_actions(self):
        from app import ResearchApp
        from unittest.mock import Mock
        app = ResearchApp.__new__(ResearchApp)
        app.status = Mock()
        app.show_text = Mock()
        record = self.record()
        app.display_backtest_result(record)
        text = app.show_text.call_args.args[0]
        self.assertIn('BACKTEST ANALYSIS', text)
        self.assertIn('buy and hold', text)
        self.assertIn('Higher-cost scenario', text)
        self.assertIn('not an unseen-data test', text)
        del record['analysis']
        app.display_backtest_result(record)
        self.assertIn('older result', app.show_text.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
