"""Shared deterministic paper controls and manually confirmed order entry."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import time
import uuid

import paper_journal
from paper_broker import MAX_FUTURE_SKEW_SECONDS, MAX_MARKET_DATA_AGE_SECONDS
from paper_execution import ExecutionLock
import saved_run
from paper_preview import latest_signal
from validation import load_validation

_STATE_ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local'))) / 'SignalForge' / 'paper'
NOTICE = (
    'Paper day limit orders. Manual orders need individual confirmation; automatic '
    'sessions require separate bounded policy approval. This execution '
    'convention differs from a historical next-open fill. IEX is not a consolidated '
    'quote; limit orders may remain unfilled. Account requests are not atomic: use '
    'a dedicated paper account and do not trade it elsewhere during this pilot. '
    'Session loss is measured from the fixed account equity at first connection, '
    'not a verified daily P&L. Transfers and other activity can affect it. Buy '
    'notional excludes broker fees; a 1% cash reserve is indicative. Stop prevents '
    'new intents only: an already committed/in-flight order may still be submitted '
    'or filled. Stop does not cancel orders or flatten holdings. Unknown, pending '
    'and partial outcomes block new submissions until reconciliation.'
    ' A limit-price notional check is not a maximum sell-proceeds cap: sell price '
    'improvement can increase proceeds. If a stop/loss limit blocks an exit, '
    'manage outstanding orders and holdings in the Alpaca paper dashboard.'
)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _journal_path(account_id):
    account = str(uuid.UUID(account_id))
    if account != account_id:
        raise ValueError('A canonical broker account UUID is required.')
    root = _STATE_ROOT
    if any(path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()) for path in (root, root.parent)):
        raise ValueError('The paper-state directory cannot be a link.')
    root.mkdir(parents=True, exist_ok=True)
    # Account identity, not the strategy/run/path, selects the one shared lock.
    return root / ('account-' + hashlib.sha256(account.encode()).hexdigest() + '.sqlite')


def _journal(session):
    return paper_journal.Journal(_journal_path(session['account_id']), account_id=session['account_id'],
                                  validation_sha256=session['validation_sha256'])


def _report(path, expected=None):
    before = _sha(path)
    report = load_validation(path)
    if _sha(path) != before or (expected is not None and before != expected):
        raise ValueError('The selected validation report changed. Reopen the paper pilot.')
    if report['conditions_met'] is not True:
        raise ValueError('The validation conditions must be met before starting this paper pilot.')
    return report, before


def _inputs(report, report_path, report_digest):
    original = Path(report['plan']['source_run_path'])
    with original.open('rb') as stream:
        raw = stream.read(50_000_001)
    if len(raw) > 50_000_000 or hashlib.sha256(raw).hexdigest() != report['plan']['source_run_sha256']:
        raise ValueError('The original backtest changed while preparing the paper decision.')
    record = json.loads(raw, object_pairs_hook=saved_run._pairs)
    return [
        {'path':str(Path(report_path).resolve()), 'sha256':report_digest},
        {'path':str(original), 'sha256':report['plan']['source_run_sha256']},
        {'path':str(saved_run._source_path(record['paper']['path'])), 'sha256':record['paper']['sha256']},
        {'path':str(saved_run._source_path(record['csv']['path'])), 'sha256':record['csv']['sha256']},
        {'path':report['later_data']['path'], 'sha256':report['later_data']['sha256']},
    ]


def _check_inputs(inputs):
    if any(_sha(item['path']) != item['sha256'] for item in inputs):
        raise ValueError('Research inputs changed before submission. Reopen the pilot.')


def _snapshot(broker, symbol):
    started = time.monotonic()
    snapshot = broker.snapshot(symbol)
    if time.monotonic() - started > 10:
        raise ValueError('Account and quote collection took too long; refresh before proceeding.')
    if snapshot['status'] != 'ACTIVE' or snapshot['blocked'] is not False or snapshot['currency'] != 'USD':
        raise ValueError('Paper account is not active, unblocked and in USD.')
    snapshot['_started_monotonic'] = started
    return snapshot


def _fresh(stamp):
    moment = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    if moment.tzinfo is None or not -MAX_FUTURE_SKEW_SECONDS <= (datetime.now(timezone.utc) - moment).total_seconds() <= MAX_MARKET_DATA_AGE_SECONDS:
        raise ValueError('The final account clock or quote is stale. Prepare again.')


def _position(snapshot, symbol):
    quantity = 0
    for row in snapshot['positions']:
        shares = Decimal(row['quantity'])
        if not shares.is_finite() or shares < 0 or shares != int(shares) or shares > 1_000_000:
            raise ValueError('Only bounded whole-share long positions are supported.')
        if row['symbol'] != symbol and shares:
            raise ValueError('Other positions require a dedicated clean paper account.')
        if row['symbol'] == symbol:
            quantity = int(shares)
    return quantity


def connect(report_path, broker, limits):
    """Open a stopped account journal without requiring an actionable quote."""
    report, digest = _report(report_path)
    symbol = report['plan']['symbol']
    normalized = json.loads(paper_journal._limits(limits))
    # start() checks the market, asset and fresh quote before an order-capable
    # decision. A stopped, read-only connection needs only account state.
    started = time.monotonic()
    snapshot = broker.account_snapshot()
    if time.monotonic() - started > 10:
        raise ValueError('Account collection took too long; reconnect before proceeding.')
    if snapshot['status'] != 'ACTIVE' or snapshot['blocked'] is not False or snapshot['currency'] != 'USD':
        raise ValueError('Paper account is not active, unblocked and in USD.')
    path = _journal_path(snapshot['account_id'])
    if path.exists():
        journal = paper_journal.Journal(path, account_id=snapshot['account_id'], validation_sha256=digest)
        if journal.inspect()['session']['limits'] != normalized:
            raise ValueError('Existing account session has different frozen limits. Do not replace its journal.')
    else:
        if snapshot['open_order_count'] or any(Decimal(row['quantity']) != 0 for row in snapshot['positions']):
            raise ValueError('A new paper pilot requires no positions and no open orders.')
        try:
            journal = paper_journal.create(path, account_id=snapshot['account_id'], validation_sha256=digest,
                                             baseline=snapshot['equity'], limits=normalized)
        except FileExistsError:
            # Another process won creation: open the same account file, never a second file.
            journal = paper_journal.Journal(path, account_id=snapshot['account_id'], validation_sha256=digest)
            if journal.inspect()['session']['limits'] != normalized:
                raise ValueError('Another process created the session with different limits.')
    journal.stop()
    return {'account_id':snapshot['account_id'], 'validation_sha256':digest,
            'validation_path':str(Path(report_path).resolve()), 'symbol':symbol}


def start(session, broker):
    with ExecutionLock(_journal_path(session['account_id'])):
        return _start(session, broker)


def _start(session, broker):
    """Caller must own the account execution lock; never submits an order."""
    report, digest = _report(session['validation_path'], session['validation_sha256'])
    inputs = _inputs(report, session['validation_path'], digest)
    journal = _journal(session)
    snapshot = _snapshot(broker, session['symbol'])
    _risk(session, journal.inspect(), snapshot)
    _check_inputs(inputs)
    journal.start(baseline=journal.inspect()['session']['baseline'])
    return journal.inspect()


def stop(session):
    journal = _journal(session)
    journal.stop()
    return journal.inspect()


def status(session):
    return _journal(session).inspect()


def _risk(session, journal_state, snapshot):
    if snapshot['account_id'] != session['account_id']:
        raise ValueError('The broker account changed.')
    if snapshot['open_order_count'] != 0:
        raise ValueError('Open orders must be reconciled before a new paper decision.')
    if snapshot['is_open'] is not True:
        raise ValueError('The regular market must be open for a new paper decision.')
    position = _position(snapshot, session['symbol'])
    frozen = journal_state['session']
    if any(intent['state'] != 'resolved' for intent in journal_state['intents']):
        raise ValueError('An earlier paper intent is unresolved. Reconcile it first; do not resubmit.')
    if journal_state['intents']:
        expected = journal_state['intents'][-1]['position_after']
        if position != expected:
            raise ValueError('Broker position differs from the last reconciled position.')
    elif position:
        raise ValueError('An unexplained position exists before the first paper intent.')
    limits = frozen['limits']
    if position > limits['max_position_shares']:
        raise ValueError('The broker position exceeds the frozen limit.')
    loss = max(Decimal(0), Decimal(frozen['baseline']) - Decimal(snapshot['equity']))
    if loss >= Decimal(limits['max_session_loss']):
        _journal(session).stop()
        raise ValueError('Session loss limit reached. The paper session is stopped.')
    return position


def _decision(session, broker):
    """Shared reviewed rules, source checks, signal and account-risk decision."""
    report, digest = _report(session['validation_path'], session['validation_sha256'])
    inputs = _inputs(report, session['validation_path'], digest)
    if report['plan']['symbol'] != session['symbol']:
        raise ValueError('The selected instrument changed.')
    rules = report['plan']['rules']
    window = max(feature['window'] or 1 for feature in rules['features'])
    start_date = (datetime.now(timezone.utc).date() - timedelta(days=min(729, max(60, (window + 20) * 2)))).isoformat()
    market = broker.completed_bars(session['symbol'], start_date)
    if market['symbol'] != session['symbol'] or market['feed'] != 'iex':
        raise ValueError('The completed market-data instrument or feed changed.')
    from paper_market_data import bars_digest
    if bars_digest(market['bars']) != market['bars_sha256']:
        raise ValueError('Completed bars changed after collection.')
    signal = latest_signal(market['bars'], rules)
    if signal['session'] != market['last_completed_session']:
        raise ValueError('The completed signal session is inconsistent.')
    journal = _journal(session); state = journal.inspect()
    if state['session']['stopped']:
        raise ValueError('Explicitly start the paper session first.')
    snapshot = _snapshot(broker, session['symbol'])
    position = _risk(session, state, snapshot)
    side = 'buy' if signal['target'] == 'long' and position == 0 else ('sell' if signal['target'] == 'flat' and position else 'none')
    _check_inputs(inputs)
    return {'inputs':inputs, 'signal':signal, 'state':state, 'snapshot':snapshot,
            'position':position, 'side':side}


def prepare(session, broker, *, quantity, limit_price):
    """Refresh the fixed signal and account, then form an unsubmitted proposal."""
    if type(quantity) is not int or not 1 <= quantity <= 1_000_000:
        raise ValueError('Enter a positive whole-share quantity.')
    price = Decimal(paper_journal._decimal(limit_price, 'limit price', positive=True))
    if price < 1 or price.as_tuple().exponent < -2:
        raise ValueError('This pilot supports limit prices of at least $1 with at most two decimals.')
    decision = _decision(session, broker)
    inputs, signal, state, snapshot, position, side = (decision[key] for key in
        ('inputs', 'signal', 'state', 'snapshot', 'position', 'side'))
    if side == 'none':
        raise ValueError('The fixed target requires no new order for this account position.')
    if side == 'sell' and quantity != position:
        raise ValueError('An exit must close the full whole-share position in this pilot.')
    limits = state['session']['limits']
    if quantity > limits['max_order_shares'] or price * quantity > Decimal(limits['max_order_notional']):
        raise ValueError('The proposal exceeds the frozen share or limit-price notional cap.')
    if side == 'buy' and (position + quantity > limits['max_position_shares'] or
        price * quantity > min(Decimal(snapshot['cash']), Decimal(snapshot['buying_power'])) * Decimal('0.99')):
        raise ValueError('The buy exceeds the position limit or available cash with the 1% reserve.')
    if any(intent['symbol'] == session['symbol'] and intent['signal_date'] == signal['session'] for intent in state['intents']):
        raise ValueError('This signal already has a recorded intent; it cannot be submitted again.')
    _check_inputs(inputs)
    return {'session':dict(session), 'prepared_at_utc':datetime.now(timezone.utc).isoformat(),
            'order':{'symbol':session['symbol'], 'signal_date':signal['session'], 'side':side,
                     'quantity':quantity, 'limit_price':str(price), 'position_before':position},
            'quote':snapshot['quote'], 'clock_timestamp':snapshot['clock_timestamp'],
            'snapshot_started_monotonic':snapshot['_started_monotonic'],
            'inputs':inputs, 'notice':NOTICE}


def dispatch(prepared, broker, *, confirmed):
    """After explicit user confirmation, persist one intent then attempt one POST."""
    if confirmed is not True:
        raise ValueError('Explicitly confirm the displayed concrete paper limit order.')
    with ExecutionLock(_journal_path(prepared['session']['account_id'])):
        return _dispatch(prepared, broker)


def _dispatch(prepared, broker, *, authorize=None):
    """Shared one-shot submission. Caller holds the execution lock.

    Automated callers supply a frozen-session authorization check, not a fake
    per-order user confirmation. It runs before claim and again before POST.
    """
    prepared = json.loads(json.dumps(prepared, allow_nan=False))
    stamp = datetime.fromisoformat(prepared['prepared_at_utc'])
    if stamp.tzinfo is None or not 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() <= 60:
        raise ValueError('The reviewed proposal expired. Refresh and review it again.')
    order = prepared['order']; session = prepared['session']
    fresh = prepare(session, broker, quantity=order['quantity'], limit_price=order['limit_price'])
    if fresh['order'] != order:
        raise ValueError('The signal or broker position changed. Review a fresh proposal.')
    if (datetime.now(timezone.utc) - stamp).total_seconds() > 60:
        raise ValueError('Refreshing took too long. Review a new proposal.')
    _check_inputs(fresh['inputs'])
    _fresh(fresh['clock_timestamp']); _fresh(fresh['quote']['timestamp'])
    journal = _journal(session)
    if authorize is not None:
        authorize(fresh, claimed=False)
    intent = journal.claim_intent(**order)
    # From this commit onward the intent is in flight. Stop cannot revoke a POST.
    try:
        _check_inputs(fresh['inputs'])
        _fresh(fresh['clock_timestamp']); _fresh(fresh['quote']['timestamp'])
        if time.monotonic() - fresh['snapshot_started_monotonic'] > 10:
            raise ValueError('The account snapshot expired while locking the intent.')
        if authorize is not None:
            authorize(fresh, claimed=True)
    except (OSError, ValueError):
        journal.stop()
        return {'client_order_id':intent['client_id'], 'outcome':'not_submitted', 'broker_status':None,
                'journal':journal.inspect(),
                'notice':'No POST was attempted because final inputs/freshness failed. The persisted intent remains blocked for manual investigation. '+NOTICE}
    try:
        outcome = broker.submit_limit(order['symbol'], order['side'], order['quantity'], order['limit_price'], intent['client_id'])
        if outcome.get('outcome') == 'known':
            _match_order(order, intent['client_id'], outcome)
            journal.observe(intent['client_id'], order_id=outcome['order_id'], status=outcome['status'],
                            filled_qty=int(Decimal(outcome['filled_quantity'])), filled_avg_price=outcome['filled_avg_price'])
    except Exception:
        # An accepted POST or subsequent local write can fail. Never repeat it.
        outcome = {'outcome':'unknown', 'client_order_id':intent['client_id']}
    return {'client_order_id':intent['client_id'], 'outcome':outcome['outcome'],
            'broker_status':outcome.get('status'), 'journal':journal.inspect(), 'notice':NOTICE}


def _match_order(intent, client_id, order):
    if (order['client_order_id'] != client_id or order['symbol'] != intent['symbol'] or
        order['side'] != intent['side'] or Decimal(order['quantity']) != intent['quantity'] or
        Decimal(order['limit_price']) != Decimal(intent['limit_price'])):
        raise ValueError('Broker order does not match the persisted intent.')
    if Decimal(order['filled_quantity']) != int(Decimal(order['filled_quantity'])):
        raise ValueError('Fractional fills are not supported in this pilot.')
    if order['filled_avg_price'] is not None and Decimal(order['filled_quantity']) > 0:
        average = Decimal(order['filled_avg_price']); limit = Decimal(intent['limit_price'])
        if (intent['side'] == 'buy' and average > limit) or (intent['side'] == 'sell' and average < limit):
            raise ValueError('The reported fill breached the stored limit price.')


def reconcile(session, broker):
    """Read by the original client ID; missing/partial outcomes stay blocked."""
    journal = _journal(session)
    for intent in journal.inspect()['intents']:
        if intent['state'] == 'resolved':
            continue
        outcome = broker.lookup(intent['client_id'])
        if outcome.get('outcome') != 'known':
            continue
        _match_order(intent, intent['client_id'], outcome)
        filled = int(Decimal(outcome['filled_quantity']))
        journal.observe(intent['client_id'], order_id=outcome['order_id'], status=outcome['status'],
                        filled_qty=filled, filled_avg_price=outcome['filled_avg_price'])
        if outcome['status'] not in paper_journal.TERMINAL:
            continue
        started = time.monotonic()
        snapshot = broker.account_snapshot()
        if time.monotonic() - started > 10:
            raise ValueError('Account reconciliation took too long. Refresh again.')
        if snapshot['account_id'] != session['account_id'] or snapshot['open_order_count'] != 0:
            raise ValueError('Account identity or open orders prevent terminal reconciliation.')
        position = _position(snapshot, intent['symbol'])
        journal.reconcile_terminal(intent['client_id'], order_id=outcome['order_id'], status=outcome['status'],
                                   filled_qty=filled, filled_avg_price=outcome['filled_avg_price'],
                                   position_after=position, positions_confirmed=True, fills_confirmed=True, confirmed=True)
    return journal.inspect()


def recover(broker):
    """Stop/reconcile by broker account even if research inputs are unavailable."""
    snapshot = broker.account_snapshot()
    path = _journal_path(snapshot['account_id'])
    if not path.exists():
        raise ValueError('This paper account has no local pilot journal to recover.')
    metadata = paper_journal.read_session(path)
    session = {'account_id':snapshot['account_id'], 'validation_sha256':metadata['validation_sha256']}
    journal = _journal(session)
    journal.stop()
    return reconcile(session, broker)
