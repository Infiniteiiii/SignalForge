"""Describe a completed simulation using the existing deterministic engine.

Comparisons are diagnostics of supplied data, never a trading approval. Neither
the benchmark nor the cost scenario searches for or changes strategy parameters.
"""
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
from pathlib import Path

from backtest import run_backtest


CENT = Decimal('0.01')
NOTICE = (
    'Earlier/later periods are a breakdown of one continuous simulation, not an '
    'independent holdout: positions and indicator history carry across the split. '
    'Later returns start at the preceding close. The rules may have been chosen '
    'after seeing all data. No parameter search or profitability approval is performed. '
    'Buy and hold enters at the second CSV bar open after the first completed close, '
    'with the same starting cash, whole-share sizing, fees and slippage. Both runs '
    'end marked at the final close with any shares still held; no liquidation costs '
    'are charged. Returns exclude dividends unless represented in the supplied data. '
    'Dates are CSV rows; missing sessions, adjustments and source quality are not '
    'verified. Drawdown uses closing equity and can miss intraday losses. '
    'These checks do not establish robustness or authorize paper/live orders.'
)


def _percent(change, start):
    if start == 0:
        return None
    return str((change / start * 100).quantize(CENT, rounding=ROUND_HALF_EVEN))


def _period(simulation, start, stop):
    rows = simulation['equity'][start:stop]
    initial = Decimal(simulation['starting_cash'] if start == 0 else simulation['equity'][start - 1]['equity'])
    ending = Decimal(rows[-1]['equity'])
    peak = initial
    worst = Decimal(0)
    for row in rows:
        value = Decimal(row['equity'])
        peak = max(peak, value)
        if peak:
            worst = max(worst, (peak - value) / peak * 100)
    fills = [fill for fill in simulation['fills'] if rows[0]['date'] <= fill['execution_date'] <= rows[-1]['date']]
    return {
        'start_date': rows[0]['date'], 'end_date': rows[-1]['date'], 'bars': len(rows),
        'starting_equity': str(initial), 'ending_equity': str(ending),
        'net_profit': str(ending - initial), 'return_percent': _percent(ending - initial, initial),
        'max_drawdown_percent': str(worst.quantize(CENT, rounding=ROUND_HALF_EVEN)),
        'fills': len(fills), 'fees': str(sum((Decimal(fill['fee']) for fill in fills), Decimal(0))),
        'ending_shares': rows[-1]['shares'],
    }


def analyze_backtest(csv_path, simulation, *, fee_bps, slippage_bps):
    """Return comparison measurements without retaining extra equity ledgers."""
    report, _stress = analyze_backtest_with_scenarios(csv_path, simulation, fee_bps=fee_bps, slippage_bps=slippage_bps)
    return report


def analyze_backtest_with_scenarios(csv_path, simulation, *, fee_bps, slippage_bps):
    """Compare an engine result with buy and hold and a fixed higher-cost rerun.

    Call with a freshly generated or reproduced engine result. Source hashes
    are checked again; no AI output, broker request or generated code is used.
    """
    for value in (fee_bps, slippage_bps):
        if type(value) is not int or not 0 <= value <= 1000:
            raise ValueError('Analysis costs must be whole basis points from 0 to 1,000.')
    source_hash = simulation['csv_sha256']
    def check_source():
        if hashlib.sha256(Path(csv_path).read_bytes()).hexdigest() != source_hash:
            raise ValueError('CSV changed; rerun the backtest before analysis.')
    check_source()
    benchmark_rules = {
        'features': [{'id': 'price', 'kind': 'close', 'window': None}],
        'entry': {'combine': 'all', 'conditions': [{'left': 'price', 'operator': 'above', 'right': {'value': '0'}}]},
        'exit': {'combine': 'all', 'conditions': [{'left': 'price', 'operator': 'below', 'right': {'value': '0'}}]},
    }
    baseline = run_backtest(csv_path, benchmark_rules, starting_cash=simulation['starting_cash'],
                            fee_bps=fee_bps, slippage_bps=slippage_bps)
    size = len(simulation['equity'])
    if (baseline['csv_sha256'] != source_hash or
        [row['date'] for row in baseline['equity']] != [row['date'] for row in simulation['equity']]):
        raise ValueError('Analysis data does not match the original simulation.')
    spans = [('Full period', 0, size)]
    split = None
    if size >= 4:
        split = max(2, min(size - 2, size * 7 // 10))
        spans.extend([('Earlier period', 0, split), ('Later period', split, size)])
    periods = []
    for label, start, stop in spans:
        strategy, benchmark = _period(simulation, start, stop), _period(baseline, start, stop)
        excess = None
        if strategy['return_percent'] is not None and benchmark['return_percent'] is not None:
            excess = str(Decimal(strategy['return_percent']) - Decimal(benchmark['return_percent']))
        periods.append({'label': label, 'strategy': strategy, 'buy_and_hold': benchmark,
                        'difference_percentage_points': excess})
    stress_fee, stress_slip = min(1000, fee_bps + 5), min(1000, slippage_bps + 5)
    higher_cost = {'fee_bps': stress_fee, 'slippage_bps': stress_slip,
                   'same_as_base': (stress_fee, stress_slip) == (fee_bps, slippage_bps),
                   'strategy': None, 'unavailable_reason': None}
    try:
        stress = run_backtest(csv_path, simulation['rules'], starting_cash=simulation['starting_cash'],
                             fee_bps=stress_fee, slippage_bps=stress_slip)
    except ValueError as exc:
        # An impossible modeled stress fill must not erase the valid base run.
        # Changed sources remain fatal and cannot be disguised as a diagnostic.
        check_source()
        stress = None
        higher_cost['unavailable_reason'] = str(exc)
    else:
        if stress['csv_sha256'] != source_hash:
            raise ValueError('Analysis data changed during the cost scenario.')
        higher_cost['strategy'] = _period(stress, 0, size)
    check_source()
    report = {
        'format_version': 1, 'csv_sha256': source_hash,
        'split_date': simulation['equity'][split]['date'] if split is not None else None,
        'split_method': 'First 70% of CSV rows, bounded to at least two rows per part; continuous history.',
        'periods': periods,
        'costs': {'fee_bps': fee_bps, 'slippage_bps': slippage_bps},
        'higher_cost': higher_cost,
        'warmup_bars': max(feature['window'] or 1 for feature in simulation['rules']['features']) - 1,
        'notice': NOTICE,
    }
    return report, stress


def analysis_measurements(analysis):
    """Return versioned measurements, excluding prose refreshed on reopening."""
    if not isinstance(analysis, dict) or set(analysis) != {
        'format_version', 'csv_sha256', 'split_date', 'split_method', 'periods',
        'costs', 'higher_cost', 'warmup_bars', 'notice',
    } or type(analysis['format_version']) is not int or analysis['format_version'] != 1:
        raise ValueError('Unsupported saved comparison report.')
    higher = analysis['higher_cost']
    if not isinstance(higher, dict) or set(higher) != {
        'fee_bps', 'slippage_bps', 'same_as_base', 'strategy', 'unavailable_reason',
    }:
        raise ValueError('Invalid saved cost comparison.')
    periods = analysis['periods']
    if not isinstance(periods, list) or len(periods) not in (1, 3) or any(
        not isinstance(period, dict) or set(period) != {
            'label', 'strategy', 'buy_and_hold', 'difference_percentage_points'
        } for period in periods
    ):
        raise ValueError('Invalid saved period comparison.')
    # User-edited explanatory text is not used or displayed by the loader.
    result = {key: value for key, value in analysis.items() if key not in ('notice', 'split_method', 'periods', 'higher_cost')}
    result['periods'] = [{key: value for key, value in period.items() if key != 'label'} for period in periods]
    result['higher_cost'] = {key: value for key, value in higher.items() if key != 'unavailable_reason'}
    return result


def format_analysis(analysis):
    """Format the analysis measurements as readable text for the result screen."""
    lines = ['BACKTEST ANALYSIS', 'Same data and starting cash; differences are percentage points.']
    for period in analysis['periods']:
        strategy, benchmark = period['strategy'], period['buy_and_hold']
        def pct(value):
            return 'unavailable (zero starting equity)' if value is None else value + '%'
        lines.append(
            period['label'] + ': ' + strategy['start_date'] + ' to ' + strategy['end_date'] +
            ' (' + str(strategy['bars']) + ' CSV bars)\n' +
            'Strategy return: ' + pct(strategy['return_percent']) +
            '; buy and hold: ' + pct(benchmark['return_percent']) +
            '; difference: ' + (period['difference_percentage_points'] or 'unavailable') + ' percentage points.\n' +
            'Closing drawdown: strategy ' + strategy['max_drawdown_percent'] +
            '%; buy and hold ' + benchmark['max_drawdown_percent'] + '%.\n' +
            'Strategy fills: ' + str(strategy['fills']) + '; fees: $' + strategy['fees'] +
            '; shares held at period end: ' + str(strategy['ending_shares']) + '.'
        )
    if analysis['split_date'] is None:
        lines.append('Earlier/later breakdown unavailable: at least four CSV bars are needed.')
    else:
        lines.append('Later period begins ' + analysis['split_date'] +
                     '. Positions and indicator history continue; this is not an unseen-data test.')
    stress = analysis['higher_cost']
    cost_description = ('Higher-cost scenario: ' + str(stress['fee_bps']) + ' fee basis points and ' +
                        str(stress['slippage_bps']) + ' slippage basis points per fill.\n')
    if stress['strategy'] is None:
        lines.append(cost_description + 'Unavailable: ' + stress['unavailable_reason'] +
                     '. The base result is retained; cost sensitivity remains unassessed.')
    else:
        lines.append(cost_description + 'Strategy return: ' + pct(stress['strategy']['return_percent']) +
                     '; net profit / loss: $' + stress['strategy']['net_profit'] +
                     '; closing drawdown: ' + stress['strategy']['max_drawdown_percent'] + '%.' +
                     (' Already at supported cost caps; same costs as the base run.' if stress['same_as_base'] else ''))
    lines.append('SMA warm-up: ' + str(analysis['warmup_bars']) +
                 ' bars before all features can be available; fewer bars may leave the run entirely flat.')
    lines.append(analysis['notice'])
    return '\n\n'.join(lines)
