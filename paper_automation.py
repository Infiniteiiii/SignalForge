"""Explicitly approved, bounded paper sessions; no AI, live endpoint or restart.

The desktop schedules tick() after each completed check. This module owns the
account execution lease and reuses the manual pilot's deterministic controls.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import json
import os
import threading
import time
import uuid

import paper_journal
import paper_pilot
from paper_execution import ExecutionLock

NOTICE = (
    'Automatic PAPER day limit orders while this app remains open, only for the '
    'approved daily strategy. Buy at the observed IEX ask (rounded down to cents); '
    'sell the whole position at the bid (rounded up). A changed quote at final '
    'review stops the session rather than chasing the price. IEX is not a '
    'consolidated quote; fills can differ from the backtest or remain unfilled. '
    'Closing, expiry, market closure, errors and unknown outcomes stop new '
    'intents. There is no automatic restart, retry, cancellation or liquidation. '
    'A committed/in-flight request may still submit or fill after Stop; manage '
    'remaining orders and holdings in the Alpaca paper dashboard. All existing '
    'frozen account limits still apply, including the original loss baseline.'
)


def normalize_policy(policy):
    ranges = {'entry_shares': (1, 1_000_000), 'interval_seconds': (30, 300),
              'duration_minutes': (1, 390), 'max_orders': (1, 20)}
    if not isinstance(policy, dict) or set(policy) != set(ranges) | {'max_spread_bps'}:
        raise ValueError('Set all five automatic paper-session settings.')
    result = {}
    for field, (low, high) in ranges.items():
        value = policy[field]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(field.replace('_', ' ') + f' must be a whole number from {low} to {high}.')
        result[field] = value
    spread = paper_journal._decimal(policy['max_spread_bps'], 'maximum spread')
    if Decimal(spread) > 100:
        raise ValueError('Maximum spread must be at most 100 basis points.')
    result['max_spread_bps'] = spread
    return result


class AutomatedSession:
    """One non-resumable authorization. Constructing this object does no IO."""
    def __init__(self, session, broker, policy):
        self._session = json.loads(json.dumps(session, allow_nan=False))
        self._broker = broker
        self._policy = normalize_policy(policy)
        self._gate = threading.Lock()
        self._stop = threading.Event()
        self._lease = None
        self._started = False
        self._active = False
        self._attempts = 0
        self._next_check = 0.0
        self._audit_path = None
        self._stop_logged = False
        self._message = 'Not started. Explicit automatic paper-session approval is required.'
        self._stop_confirmed = None
        self._draining = False
        self._completed = False
        self._orders = []
        self._orders_observed_at = None

    @property
    def active(self):
        return self._active and not self._stop.is_set()

    def status(self):
        return {'status': ('reconciling' if self._draining else 'running') if self.active else ('completed' if self._completed else 'stopped'), 'active': self.active,
                'message': self._message, 'orders_attempted': self._attempts,
                'stop_confirmed': self._stop_confirmed, 'orders': [dict(row) for row in self._orders],
                'new_orders_enabled': self.active and not self._draining,
                'orders_observed_at': self._orders_observed_at}

    def _remember_orders(self, state):
        self._orders_observed_at = datetime.now(timezone.utc).isoformat()
        self._orders = [{key: row[key] for key in ('symbol','signal_date','side','quantity',
            'limit_price','state','broker_status','filled_qty','filled_avg_price','position_after')}
            for row in state['intents'][self._initial_count:]]

    def _audit(self, event, **fields):
        if self._audit_path is None:
            return
        if self._audit_path.is_symlink() or self._audit_path.stat().st_size > 512_000:
            raise ValueError('Automatic paper audit is unavailable.')
        row = {'event': event, 'at_utc': datetime.now(timezone.utc).isoformat(), **fields}
        with self._audit_path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + '\n')
            stream.flush(); os.fsync(stream.fileno())

    def start(self, *, confirmed):
        if confirmed is not True:
            raise ValueError('Explicitly approve the displayed automatic PAPER session policy.')
        if not self._gate.acquire(blocking=False):
            raise ValueError('A paper-session operation is already running.')
        try:
            if self._started or self._stop.is_set():
                raise ValueError('Create and explicitly review a new session; automatic restart is disabled.')
            self._started = True
            path = paper_pilot._journal_path(self._session['account_id'])
            self._lease = ExecutionLock(path).acquire()
            state = paper_pilot.status(self._session)
            self._frozen = state['session']
            limits = self._frozen['limits']
            if self._policy['entry_shares'] > min(limits['max_order_shares'], limits['max_position_shares']):
                raise ValueError('Automatic entry size exceeds the frozen account limits.')
            self._initial_count = len(state['intents'])
            self._begin_utc = datetime.now(timezone.utc)
            self._expires_utc = self._begin_utc + timedelta(minutes=self._policy['duration_minutes'])
            self._begin_monotonic = time.monotonic()
            self._deadline = self._begin_monotonic + self._policy['duration_minutes'] * 60
            self._audit_path = path.with_name(path.stem + '-automation-' + uuid.uuid4().hex + '.jsonl')
            with self._audit_path.open('x', encoding='utf-8'):
                pass
            self._audit('approved', session=self._session, policy=self._policy,
                        limits=limits, baseline=self._frozen['baseline'],
                        expires_at_utc=self._expires_utc.isoformat(), initial_intents=self._initial_count)
            self._check_authority(check_stopped=False)
            paper_pilot._start(self._session, self._broker)
            self._check_authority()
            self._active = True
            self._message = 'Approved. Automatic checks can now submit paper orders within the displayed limits.'
            return self.status()
        except Exception:
            self._stop.set()
            # A failed lease acquisition must not stop another owner's session.
            if self._lease is not None:
                self._finish('Automatic session could not start; review account state before trying again.')
            raise
        finally:
            self._gate.release()

    def _check_authority(self, *, check_stopped=True, claimed=False, observe_only=False):
        now, mono = datetime.now(timezone.utc), time.monotonic()
        if (self._stop.is_set() or not self._begin_utc <= now < self._expires_utc or
                not self._begin_monotonic <= mono < self._deadline):
            raise ValueError('Automatic paper approval stopped or expired.')
        state = paper_pilot.status(self._session)
        if any(state['session'][key] != self._frozen[key] for key in
               ('account_id', 'validation_sha256', 'baseline', 'limits')):
            raise ValueError('The approved account policy changed.')
        if observe_only and (not self._draining or not state['session']['stopped']):
            raise ValueError('Read-only completion requires new intents to remain stopped.')
        if not observe_only and check_stopped and state['session']['stopped']:
            raise ValueError('The paper session was stopped. Review a new authorization to restart.')
        count = len(state['intents']) - self._initial_count
        if count < 0 or count > self._policy['max_orders'] or (not observe_only and not claimed and count >= self._policy['max_orders']):
            raise ValueError('Automatic paper order-attempt budget exhausted.')
        self._attempts = count
        return state

    def _price(self, quote, side):
        paper_pilot._fresh(quote['timestamp'])
        bid = Decimal(paper_journal._decimal(quote['bid'], 'bid', positive=True))
        ask = Decimal(paper_journal._decimal(quote['ask'], 'ask', positive=True))
        if bid > ask or (ask - bid) / ((ask + bid) / 2) * 10000 > Decimal(self._policy['max_spread_bps']):
            raise ValueError('The quote exceeds the approved spread limit.')
        price = (ask if side == 'buy' else bid).quantize(
            Decimal('.01'), rounding=ROUND_FLOOR if side == 'buy' else ROUND_CEILING)
        if price < 1:
            raise ValueError('Automatic paper orders require prices of at least $1.')
        return str(price)

    def _authorize(self, prepared, *, claimed):
        if self._draining:
            raise ValueError('Read-only completion cannot authorize an order.')
        self._check_authority(claimed=claimed)
        order = prepared['order']
        if prepared['session'] != self._session or order['symbol'] != self._session['symbol']:
            raise ValueError('Automatic order does not match the approved session.')
        if (order['side'] == 'buy' and order['quantity'] != self._policy['entry_shares'] or
                order['side'] == 'sell' and order['quantity'] != order['position_before'] or
                order['side'] not in ('buy', 'sell')):
            raise ValueError('Automatic order does not match the approved sizing policy.')
        if Decimal(order['limit_price']) != Decimal(self._price(prepared['quote'], order['side'])):
            raise ValueError('The quote changed before dispatch; review a new paper session.')
        if not claimed:
            self._audit('order_authorized', order=order)

    def tick(self):
        """One non-overlapping check; never retry unknown submissions."""
        if not self._gate.acquire(blocking=False):
            return self.status()
        try:
            if not self._active:
                return self.status()
            self._check_authority(observe_only=self._draining)
            if time.monotonic() < self._next_check:
                return self.status()
            # Known pending/partial orders are read by their original IDs. An
            # uncertain lookup terminates automation instead of retrying orders.
            state = paper_pilot.status(self._session)
            unresolved = [row for row in state['intents'] if row['state'] != 'resolved']
            if any(row['state'] == 'unknown' for row in unresolved):
                raise ValueError('An unknown paper order requires manual investigation.')
            if unresolved:
                session = self._session
                owner = self
                class KnownLookup:
                    def lookup(self, client_id):
                        result = owner._broker.lookup(client_id)
                        if result.get('outcome') != 'known':
                            raise ValueError('Paper lookup did not establish the outcome.')
                        return result
                    def account_snapshot(self):
                        return owner._broker.account_snapshot()
                state = paper_pilot.reconcile(session, KnownLookup())
                # Even while waiting, enforce account loss/position protections.
                self._remember_orders(state)
                self._check_pending_risk(state, read_only=self._draining)
                if any(row['state'] != 'resolved' for row in state['intents']):
                    self._message = 'Waiting for the existing order; no new order or retry is allowed.'
                    return self.status()
            if self._draining:
                self._remember_orders(state)
                self._check_authority(observe_only=True)
                self._completed = True
                self._finish('Paper order checks completed. All session orders reached a final status and positions were reconciled. Holdings may remain; no further orders are enabled.')
                return self.status()
            decision = paper_pilot._decision(self._session, self._broker)
            self._check_authority()
            signal = decision['signal']['session']
            if decision['side'] == 'none' or any(row['signal_date'] == signal and
                    row['symbol'] == self._session['symbol'] for row in decision['state']['intents']):
                self._message = 'Checked completed daily signal: no new order needed or this signal was already used.'
                return self.status()
            quantity = self._policy['entry_shares'] if decision['side'] == 'buy' else decision['position']
            price = self._price(decision['snapshot']['quote'], decision['side'])
            prepared = paper_pilot.prepare(self._session, self._broker, quantity=quantity, limit_price=price)
            if prepared['order']['side'] != decision['side'] or prepared['order']['signal_date'] != signal:
                raise ValueError('The completed signal changed during preparation.')
            result = paper_pilot._dispatch(prepared, self._broker, authorize=self._authorize)
            self._attempts = len(result['journal']['intents']) - self._initial_count
            self._remember_orders(result['journal'])
            self._audit('submission_result', client_id=result['client_order_id'],
                        outcome=result['outcome'], broker_status=result['broker_status'])
            if result['outcome'] != 'known':
                raise ValueError('The submission outcome needs manual investigation; no retry is allowed.')
            if self._attempts >= self._policy['max_orders']:
                paper_pilot.stop(self._session)
                self._stop_confirmed = True
                self._draining = True
                self._audit('reconciling_only', orders_attempted=self._attempts)
                self._message = 'Order limit reached: new orders are stopped. Checking the existing order until its final status and position are reconciled, or this session expires.'
            else:
                self._message = 'One paper order attempted. Waiting for reconciliation before any next order.'
            return self.status()
        except Exception:
            self._finish('Automatic checks stopped after an account, data, policy or order check failed. '
                         'Use Monitor/Reconcile and the paper dashboard before approving another session.')
            return self.status()
        finally:
            self._next_check = time.monotonic() + self._policy['interval_seconds']
            if self._stop.is_set() and self._lease is not None:
                self._finish(self._message)
            self._gate.release()

    def _check_pending_risk(self, state, *, read_only=False):
        started = time.monotonic()
        snapshot = self._broker.account_snapshot() if read_only else paper_pilot._snapshot(self._broker, self._session['symbol'])
        if time.monotonic() - started > 10 or snapshot['status'] != 'ACTIVE' or snapshot['blocked'] is not False or snapshot['currency'] != 'USD':
            raise ValueError('Account read failed its operational checks.')
        if not read_only:
            paper_pilot._fresh(snapshot['clock_timestamp']); paper_pilot._fresh(snapshot['quote']['timestamp'])
        if snapshot['account_id'] != self._session['account_id'] or (not read_only and snapshot['is_open'] is not True):
            raise ValueError('Account changed or regular market closed.')
        position = paper_pilot._position(snapshot, self._session['symbol'])
        last = state['intents'][-1]
        expected = last['position_before'] + (last['filled_qty'] if last['side'] == 'buy' else -last['filled_qty'])
        if position != expected or position > self._frozen['limits']['max_position_shares']:
            raise ValueError('Position does not match the reconciled cumulative fills.')
        if max(Decimal(0), Decimal(self._frozen['baseline']) - Decimal(snapshot['equity'])) >= Decimal(self._frozen['limits']['max_session_loss']):
            raise ValueError('Frozen session loss limit reached.')
        if snapshot['open_order_count'] > 1 or (last['state'] == 'resolved' and snapshot['open_order_count']):
            raise ValueError('Unexpected open orders require manual reconciliation.')
        self._check_authority(observe_only=read_only)

    def _finish(self, message):
        self._stop.set(); self._active = False; self._message = message
        try:
            paper_pilot.stop(self._session)
            self._stop_confirmed = True
        except Exception:
            self._stop_confirmed = False
            self._message += ' Local journal stop could not be confirmed; check the paper dashboard.'
        try:
            if not self._stop_logged:
                self._audit('stopped', orders_attempted=self._attempts, stop_confirmed=self._stop_confirmed,
                            completed=self._completed, orders=self._orders)
                self._stop_logged = True
        except Exception:
            self._message += ' Local audit write failed; the order journal remains the recovery source.'
        finally:
            if self._lease is not None:
                self._lease.release(); self._lease = None

    def stop(self):
        """Signal immediately; an already committed/in-flight order may finish."""
        self._stop.set()
        try:
            paper_pilot.stop(self._session)
            self._stop_confirmed = True
        except Exception:
            self._stop_confirmed = False
        self._message = 'Stopped new automatic intents. Existing orders and positions remain.'
        if not self._stop_confirmed:
            self._message += ' Local journal stop could not be confirmed; check the paper dashboard.'
        if self._gate.acquire(blocking=False):
            try:
                self._finish(self._message)
            finally:
                self._gate.release()
        return self.status()


def format_status(value):
    """Plain-language session progress; fill observations are not profit claims."""
    lines=['PAPER SESSION - '+value['status'].upper(), value['message'],
           'Submission attempts: '+str(value['orders_attempted']),
           'New orders: '+('enabled within the approved policy' if value.get('new_orders_enabled') else 'disabled')]
    for order in value.get('orders', []):
        lines.append(f"{order['symbol']} {order['side']} {order['quantity']} shares at limit ${order['limit_price']} | "
                     f"broker: {order['broker_status'] or 'unknown'} | filled: {order['filled_qty']} | local: {order['state']}")
        if order['filled_avg_price'] is not None:
            lines.append('Observed average fill: $'+order['filled_avg_price'])
        if order['position_after'] is not None:
            lines.append('Reconciled shares remaining: '+str(order['position_after']))
    lines.append('Acceptance is not a fill. Completion does not mean profitable or flat. Stop does not cancel orders or close holdings.')
    if value.get('orders_observed_at'):
        lines.append('Cached local order observations as of '+value['orders_observed_at']+'. Use Monitor for a fresh account read.')
    return '\n\n'.join(lines)
