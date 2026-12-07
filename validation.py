"""Evaluate frozen saved rules on a separate, strictly later CSV; no orders."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re

from backtest import run_backtest
from backtest_analysis import analyze_backtest_with_scenarios, analysis_measurements, format_analysis
import saved_run


NOTICE = (
    'Later-data check only; conditions met is not a strategy approval or proof of '
    'future profitability. The instrument, data-source match and prior exposure '
    'are user statements. A later date does not prove the data was unseen during '
    'research. Rules, costs and criteria are copied into a plan before evaluation; '
    'editable hashes and timestamps do not authenticate that history. Repeated '
    'tests or changed criteria can overfit this data. The later run starts flat '
    'with the original starting cash and cold indicators; no original position '
    'or signal is carried into it. Warm-up consumes later CSV bars. Ending shares '
    'are marked at the last close without forced liquidation or closing costs. '
    'Calendar completeness, adjustments, paper fidelity and instrument identity '
    'are not independently verified. No AI call, parameter search or broker '
    'request occurs during validation.'
)
EXPOSURES = ('not_seen', 'already_seen', 'unknown')


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode('utf-8')).hexdigest()


def _criteria(min_bars, min_roundtrips, max_drawdown):
    if type(min_bars) is not int or not 2 <= min_bars <= 100000:
        raise ValueError('Minimum eligible bars must be a whole number from 2 to 100,000.')
    if type(min_roundtrips) is not int or not 1 <= min_roundtrips <= 50000:
        raise ValueError('Minimum completed round trips must be from 1 to 50,000.')
    if not isinstance(max_drawdown, str) or len(max_drawdown) > 10:
        raise ValueError('Maximum drawdown must be decimal text from 0 to 100.')
    try:
        amount = Decimal(max_drawdown)
    except InvalidOperation:
        raise ValueError('Maximum drawdown must be a decimal from 0 to 100.') from None
    if not amount.is_finite() or not 0 <= amount <= 100 or amount.as_tuple().exponent < -2:
        raise ValueError('Maximum drawdown must be from 0 to 100 with at most two decimal places.')
    return {'min_eligible_bars': min_bars, 'min_roundtrips': min_roundtrips,
            'max_drawdown_percent': str(amount)}


def create_plan(run_path, *, symbol, min_bars, min_roundtrips, max_drawdown):
    """Snapshot reproduced source rules and explicit user criteria before a check."""
    if not isinstance(symbol, str) or not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}', symbol):
        raise ValueError('Enter an uppercase instrument symbol.')
    criteria = _criteria(min_bars, min_roundtrips, max_drawdown)
    source = saved_run.load_run(run_path)
    record = source['record']
    body = {
        'format_version': 1, 'kind': 'later_data_validation_plan',
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'source_run_path': source['run_path'], 'source_run_sha256': source['run_sha256'],
        'original_end_date': record['simulation']['end_date'], 'symbol': symbol,
        'rules': record['simulation']['rules'], 'assumptions': record['assumptions'],
        'criteria': criteria,
    }
    return json.loads(_canonical({**body, 'plan_sha256': _digest(body)}))


def _verify_plan(plan):
    fields = {'format_version', 'kind', 'created_at_utc', 'source_run_path', 'source_run_sha256',
              'original_end_date', 'symbol', 'rules', 'assumptions', 'criteria', 'plan_sha256'}
    if not isinstance(plan, dict) or set(plan) != fields or type(plan['format_version']) is not int or plan['format_version'] != 1 or plan['kind'] != 'later_data_validation_plan':
        raise ValueError('Choose a supported validation plan.')
    if plan['plan_sha256'] != _digest({key: value for key, value in plan.items() if key != 'plan_sha256'}):
        raise ValueError('The validation plan changed. Freeze a new plan before testing.')
    criteria = plan['criteria']
    if not isinstance(criteria, dict) or set(criteria) != {'min_eligible_bars', 'min_roundtrips', 'max_drawdown_percent'}:
        raise ValueError('The validation criteria are invalid.')
    _criteria(criteria['min_eligible_bars'], criteria['min_roundtrips'], criteria['max_drawdown_percent'])
    if not isinstance(plan['symbol'], str) or not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}', plan['symbol']):
        raise ValueError('The validation instrument is invalid.')
    source = saved_run.load_run(plan['source_run_path'])
    record = source['record']
    if (source['run_sha256'] != plan['source_run_sha256'] or
        record['simulation']['end_date'] != plan['original_end_date'] or
        _canonical(record['simulation']['rules']) != _canonical(plan['rules']) or
        _canonical(record['assumptions']) != _canonical(plan['assumptions'])):
        raise ValueError('The original backtest or frozen assumptions changed. Create a new plan.')
    return source


def _check_source(source):
    record = source['record']
    for path, expected in (
        (source['run_path'], source['run_sha256']),
        (saved_run._source_path(record['paper']['path']), record['paper']['sha256']),
        (saved_run._source_path(record['csv']['path']), record['csv']['sha256']),
    ):
        if saved_run._sha(path) != expected:
            raise ValueError('The original run or its inputs changed during validation.')


def _exact_drawdown(simulation):
    peak = Decimal(simulation['starting_cash'])
    worst = Decimal(0)
    for row in simulation['equity']:
        value = Decimal(row['equity'])
        peak = max(peak, value)
        if peak:
            worst = max(worst, (peak - value) / peak * 100)
    return worst


def evaluate_plan(plan, later_csv, *, same_instrument_source, prior_exposure):
    """Apply frozen rules to later data; report all predeclared conditions."""
    # Make an independent snapshot so caller mutations cannot change this run.
    plan = json.loads(_canonical(plan))
    if same_instrument_source is not True:
        raise ValueError('Confirm the later CSV matches the original instrument and data conventions.')
    if prior_exposure not in EXPOSURES:
        raise ValueError('State whether you have already seen the later data, or choose unknown.')
    source = _verify_plan(plan)
    path = Path(later_csv).resolve()
    later_hash = saved_run._sha(path)
    assumptions = plan['assumptions']
    simulation = run_backtest(path, plan['rules'], starting_cash=assumptions['starting_cash_usd'],
                              fee_bps=assumptions['fee_bps'], slippage_bps=assumptions['slippage_bps'])
    if simulation['csv_sha256'] != later_hash:
        raise ValueError('Later data changed before the validation run.')
    if simulation['start_date'] <= plan['original_end_date']:
        raise ValueError('Every validation date must be strictly after the original backtest end date.')
    analysis, stress_ledger = analyze_backtest_with_scenarios(path, simulation, fee_bps=assumptions['fee_bps'], slippage_bps=assumptions['slippage_bps'])
    window = max(feature['window'] or 1 for feature in plan['rules']['features'])
    eligible = max(0, simulation['sessions'] - window)
    roundtrips = sum(fill['side'] == 'sell' for fill in simulation['fills'])
    stress = analysis['higher_cost']['strategy']
    criteria = plan['criteria']
    limit = Decimal(criteria['max_drawdown_percent'])
    checks = {
        'enough_eligible_bars': eligible >= criteria['min_eligible_bars'],
        'enough_completed_roundtrips': roundtrips >= criteria['min_roundtrips'],
        'positive_base_net_profit': Decimal(simulation['net_profit']) > 0,
        'base_drawdown_within_limit': _exact_drawdown(simulation) <= limit,
        'higher_cost_assessable': stress is not None and not analysis['higher_cost']['same_as_base'],
        'positive_higher_cost_net_profit': stress is not None and Decimal(stress['net_profit']) > 0,
        'higher_cost_drawdown_within_limit': stress_ledger is not None and _exact_drawdown(stress_ledger) <= limit,
    }
    if saved_run._sha(path) != later_hash:
        raise ValueError('The later data changed during validation.')
    _check_source(source)
    return {
        'format_version': 1, 'kind': 'later_data_validation_report',
        'created_at_utc': datetime.now(timezone.utc).isoformat(), 'plan': plan,
        'later_data': {'path': str(path), 'sha256': later_hash,
                       'same_instrument_source': True, 'prior_exposure': prior_exposure},
        'simulation': simulation, 'analysis': analysis, 'eligible_bars': eligible,
        'completed_roundtrips': roundtrips, 'checks': checks,
        'conditions_met': all(checks.values()), 'notice': NOTICE,
    }


def load_validation(path):
    """Reproduce a report using its original run, later data and frozen plan."""
    path = Path(path).resolve()
    try:
        if path.stat().st_size > 50_000_000:
            raise ValueError('Validation report is too large.')
        raw = path.read_bytes()
        if len(raw) > 50_000_000:
            raise ValueError('Validation report is too large.')
        report = json.loads(raw, object_pairs_hook=saved_run._pairs)
        keys = {'format_version', 'kind', 'created_at_utc', 'plan', 'later_data', 'simulation',
                'analysis', 'eligible_bars', 'completed_roundtrips', 'checks', 'conditions_met', 'notice'}
        if not isinstance(report, dict) or set(report) != keys or type(report['format_version']) is not int or report['format_version'] != 1 or report['kind'] != 'later_data_validation_report':
            raise ValueError('Choose a saved later-data validation report.')
        data = report['later_data']
        fresh = evaluate_plan(report['plan'], data['path'], same_instrument_source=data['same_instrument_source'], prior_exposure=data['prior_exposure'])
        def measured(value):
            result = {key: item for key, item in value.items() if key not in ('created_at_utc', 'notice', 'analysis')}
            return {**result, 'analysis': analysis_measurements(value['analysis'])}
        if _canonical(measured(fresh)) != _canonical(measured(report)):
            raise ValueError('The saved validation report does not reproduce.')
        if hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(raw).digest():
            raise ValueError('The saved validation report changed while reopening.')
        # Display regenerated text; the saved wording is not trusted.
        fresh['created_at_utc'] = report['created_at_utc']
        return fresh
    except (OSError, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError('The validation report or its source files could not be read.') from None


def format_validation(report):
    """Describe user-defined check results without approving execution."""
    plan = report['plan']; criteria = plan['criteria']; simulation = report['simulation']
    exposure = {'not_seen': 'User states not previously seen', 'already_seen': 'User states already seen', 'unknown': 'Prior exposure unknown'}
    labels = {
        'enough_eligible_bars': 'Minimum eligible bars after cold warm-up',
        'enough_completed_roundtrips': 'Minimum completed round trips',
        'positive_base_net_profit': 'Positive base net profit',
        'base_drawdown_within_limit': 'Base closing drawdown within limit',
        'higher_cost_assessable': 'Higher-cost scenario available with increased costs',
        'positive_higher_cost_net_profit': 'Positive higher-cost net profit',
        'higher_cost_drawdown_within_limit': 'Higher-cost closing drawdown within limit',
    }
    lines = [
        'LATER-DATA VALIDATION — ' + ('USER CONDITIONS MET' if report['conditions_met'] else 'USER CONDITIONS NOT MET'),
        'No trading approval is issued.',
        'Instrument: ' + plan['symbol'] + ' (user supplied; matching source/conventions confirmed by user).',
        exposure[report['later_data']['prior_exposure']] + '; this statement is not independently verified.',
        'Original period ends: ' + plan['original_end_date'] + '\nLater period: ' + simulation['start_date'] + ' to ' + simulation['end_date'],
        'Frozen criteria: at least ' + str(criteria['min_eligible_bars']) + ' eligible execution bars after warm-up; ' +
        str(criteria['min_roundtrips']) + ' completed round trips; maximum closing drawdown ' + criteria['max_drawdown_percent'] + '% in base and higher-cost runs; positive net profit in both.',
        'Drawdown limits use unrounded calculations from the closing-equity ledgers. Displayed percentages are rounded.',
        'Observed: ' + str(report['eligible_bars']) + ' eligible bars; ' + str(report['completed_roundtrips']) +
        ' completed round trips; ' + str(simulation['ending_shares']) + ' shares still held at the end.',
        '\n'.join(('MET: ' if result else 'NOT MET: ') + labels[name] for name, result in report['checks'].items()),
        format_analysis(report['analysis']), NOTICE,
    ]
    return '\n\n'.join(lines)
