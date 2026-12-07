"""Observe the existing paper pilot using GET-only broker access."""
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
import json
import re

import monitor_store
import paper_journal
import paper_pilot

NOTICE = (
    'Paper monitor: no broker orders, cancellations or liquidation. It can '
    'reconcile the local journal and stop NEW local intents on errors or risk '
    'issues. It cannot revoke an in-flight request. Account reads are separate '
    'and may race fills or outside activity. Equity change includes unrealized '
    'marks, fees, transfers and any other account activity; it is not verified '
    'strategy P&L. Sampled drawdown starts at the first successful observation '
    'and misses losses between samples. Order quantities and average prices are '
    'cumulative broker-order snapshots, not transaction-level executions. Details '
    'show the latest ten intents; state counts cover the whole local journal. '
    'History gaps and editable local files prevent claims of complete or '
    'authenticated trading performance. Monitoring does not approve trading. '
    'Pausing monitoring does not cancel orders or stop an otherwise running '
    'pilot. Manage outstanding orders/holdings in the Alpaca paper dashboard.'
)
ISSUES = {
    'refresh_failed':'Fresh account/order state could not be established. Automatic refresh is paused.',
    'stop_unconfirmed':'A local stop could not be confirmed. Check the broker dashboard and local journal.',
    'journal_invariant':'More than one unresolved intent exists; no broker lookup loop was attempted.',
    'reconciliation_incomplete':'Order reconciliation did not establish consistent terminal fills/positions.',
    'account_inactive':'Account is inactive, blocked or not in USD.',
    'position_mismatch':'Broker positions do not match the latest cumulative local order state.',
    'position_limit':'Current holdings exceed the frozen share limit.',
    'session_loss':'The fixed session-equity loss limit has been reached.',
    'open_orders':'Broker reports open orders; new paper submissions remain blocked.',
    'unresolved_intent':'A local order outcome is unknown, pending, partial or not yet reconciled.',
}


def _json(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def _account(value, account_id):
    if value['account_id']!=account_id:
        raise ValueError('The monitor account changed.')
    if type(value['blocked']) is not bool or type(value['open_order_count']) is not int or not 0<=value['open_order_count']<500:
        raise ValueError('Invalid account restrictions or orders.')
    for field,pattern in (('status',r'[A-Z_]{1,100}'),('currency',r'[A-Z]{3}')):
        if not isinstance(value[field],str) or not re.fullmatch(pattern,value[field]):
            raise ValueError('Invalid account state.')
    result={key:value[key] for key in ('account_id','status','currency','blocked','open_order_count')}
    for field in ('equity','cash','buying_power'):
        result[field]=paper_journal._decimal(value[field],field)
    if not isinstance(value['positions'],list) or len(value['positions'])>1000:
        raise ValueError('Invalid position list.')
    positions=[]; seen=set()
    for row in value['positions']:
        symbol=row['symbol']
        if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}',symbol) or symbol in seen:
            raise ValueError('Invalid position symbol.')
        seen.add(symbol)
        quantity=Decimal(paper_journal._decimal(row['quantity'],'position'))
        if quantity!=quantity.to_integral_value() or quantity>1_000_000:
            raise ValueError('Unsupported position quantity.')
        positions.append({'symbol':symbol,'quantity':str(quantity)})
    result['positions']=positions
    return result


def _journal_summary(state):
    counts=dict(Counter(item['state'] for item in state['intents']))
    return {'stopped':state['session']['stopped'], 'intent_count':len(state['intents']),
            'state_counts':counts, 'recent_orders':state['intents'][-10:],
            'fingerprint':hashlib.sha256(_json(state['intents']).encode()).hexdigest()}


def _store(session):
    path=paper_pilot._journal_path(session['account_id']).with_suffix('.monitor.sqlite')
    return monitor_store.open_store(path,account_id=session['account_id'],
                                    validation_sha256=session['validation_sha256'],baseline=session['baseline'])


def _require_observer(observer):
    if getattr(observer,'read_only',False) is not True:
        raise ValueError('Monitoring requires the GET-only paper observer.')


def connect(observer):
    """Bind to an existing account journal; do not start or stop the pilot."""
    _require_observer(observer)
    observer.begin_refresh()
    try:
        snapshot=observer.account_snapshot()
        account_id=snapshot['account_id']
        _account(snapshot,account_id)
        path=paper_pilot._journal_path(account_id)
        if not path.exists():
            raise ValueError('This account has no paper pilot journal. Connect the manual pilot first.')
        state=paper_journal.read_session(path)
        if state['account_id']!=account_id:
            raise ValueError('The local journal belongs to another account.')
        session={key:state[key] for key in ('account_id','validation_sha256','baseline','limits')}
        _store(session)
        return session
    finally:
        observer.end_refresh()


def _stop(session):
    try:
        paper_pilot.stop(session)
        return True
    except Exception:
        return False


def refresh(session, observer):
    """Record one bounded observation; errors stop new intents and never retry."""
    _require_observer(observer)
    observer.begin_refresh()
    account=None; account_read=None; summary=None; issues=[]; stop_confirmed=None; ok=False
    try:
        journal=paper_pilot._journal(session)
        before=journal.inspect()
        if any(before['session'][key]!=session[key] for key in ('baseline','limits')):
            raise ValueError('The frozen monitor/session settings changed.')
        _account(observer.account_snapshot(),session['account_id'])
        unresolved=[item for item in before['intents'] if item['state']!='resolved']
        if len(unresolved)>1:
            issues.append('journal_invariant')
        else:
            try:
                paper_pilot.reconcile(session,observer)
            except ValueError:
                issues.append('reconciliation_incomplete')
        read_started=datetime.now(timezone.utc).isoformat()
        account=_account(observer.account_snapshot(),session['account_id'])
        account_read={'started_at':read_started,'completed_at':datetime.now(timezone.utc).isoformat()}
        state=journal.inspect()
        if account['status']!='ACTIVE' or account['blocked'] or account['currency']!='USD':
            issues.append('account_inactive')
        actual={row['symbol']:int(Decimal(row['quantity'])) for row in account['positions'] if Decimal(row['quantity'])}
        expected={}
        if state['intents']:
            last=state['intents'][-1]
            quantity=last['position_after'] if last['state']=='resolved' else last['position_before']+(last['filled_qty'] if last['side']=='buy' else -last['filled_qty'])
            if quantity: expected[last['symbol']]=quantity
        if actual!=expected: issues.append('position_mismatch')
        if sum(actual.values())>session['limits']['max_position_shares']:
            issues.append('position_limit')
        loss=max(Decimal(0),Decimal(session['baseline'])-Decimal(account['equity']))
        if loss>=Decimal(session['limits']['max_session_loss']): issues.append('session_loss')
        if account['open_order_count']: issues.append('open_orders')
        if any(item['state']!='resolved' for item in state['intents']): issues.append('unresolved_intent')
        risk=set(issues)-{'open_orders','unresolved_intent'}
        if risk:
            stop_confirmed=_stop(session)
            if not stop_confirmed: issues.append('stop_unconfirmed')
            state=journal.inspect()
        summary=_journal_summary(state)
        ok=not {'journal_invariant','reconciliation_incomplete','stop_unconfirmed'}.intersection(issues)
    except Exception:
        # Never persist raw exception/API text: it may contain private context.
        issues=['refresh_failed']
        account=None
        account_read=None
        stop_confirmed=_stop(session)
        if not stop_confirmed: issues.append('stop_unconfirmed')
        try: summary=_journal_summary(paper_pilot.status(session))
        except Exception: summary=None
    finally:
        observer.end_refresh()
    payload={'refresh_ok':ok,'account':account,'account_read':account_read,'journal':summary,
             'issues':list(dict.fromkeys(issues)),'stop_confirmed':stop_confirmed}
    observed_at=datetime.now(timezone.utc).isoformat()
    try:
        _validate_payload(session,payload)
        _store(session).append(observed_at,payload)
    except Exception:
        stopped=_stop(session)
        raise ValueError('Observation could not be saved; automatic refresh must pause. '+
                         ('New local intents were stopped.' if stopped else 'Local stop could not be confirmed. Check the broker dashboard.')) from None
    return build_report(session)


def _validate_payload(session,value):
    if not isinstance(value,dict) or set(value)!={'refresh_ok','account','account_read','journal','issues','stop_confirmed'}:
        raise ValueError('Invalid monitor observation.')
    if type(value['refresh_ok']) is not bool or value['stop_confirmed'] is not None and type(value['stop_confirmed']) is not bool:
        raise ValueError('Invalid observation status.')
    if not isinstance(value['issues'],list) or len(value['issues'])>len(ISSUES) or any(code not in ISSUES for code in value['issues']):
        raise ValueError('Invalid monitor issue.')
    if value['account'] is not None:
        if _account(value['account'],session['account_id'])!=value['account']:
            raise ValueError('Invalid saved account snapshot.')
        interval=value['account_read']
        if not isinstance(interval,dict) or set(interval)!={'started_at','completed_at'}:
            raise ValueError('Account read timestamps are missing.')
        for stamp in interval.values(): monitor_store._timestamp(stamp)
        if datetime.fromisoformat(interval['started_at'])>datetime.fromisoformat(interval['completed_at']):
            raise ValueError('Account read timestamps went backwards.')
    elif value['refresh_ok']:
        raise ValueError('A successful refresh requires an account snapshot.')
    elif value['account_read'] is not None:
        raise ValueError('A failed account read cannot have fresh account timestamps.')
    journal=value['journal']
    if journal is None:
        if value['refresh_ok']: raise ValueError('A successful refresh requires local journal state.')
        return
    if not isinstance(journal,dict) or set(journal)!={'stopped','intent_count','state_counts','recent_orders','fingerprint'}:
        raise ValueError('Invalid monitor journal summary.')
    if type(journal['stopped']) is not bool or type(journal['intent_count']) is not int or not 0<=journal['intent_count']<=10000:
        raise ValueError('Invalid journal counts.')
    counts=journal['state_counts']
    if not isinstance(counts,dict) or any(key not in paper_journal.STATES or type(number) is not int or number<0 for key,number in counts.items()) or sum(counts.values())!=journal['intent_count']:
        raise ValueError('Invalid journal state counts.')
    if not isinstance(journal['fingerprint'],str) or not re.fullmatch(r'[0-9a-f]{64}',journal['fingerprint']):
        raise ValueError('Invalid journal fingerprint.')
    if not isinstance(journal['recent_orders'],list) or len(journal['recent_orders'])!=min(10,journal['intent_count']):
        raise ValueError('Invalid recent-order snapshot.')
    keys={'client_id','symbol','signal_date','side','quantity','limit_price','position_before','state','order_id','broker_status','filled_qty','filled_avg_price','position_after'}
    for order in journal['recent_orders']:
        if not isinstance(order,dict) or set(order)!=keys or order['state'] not in paper_journal.STATES:
            raise ValueError('Invalid saved order summary.')
        paper_journal._text(order['client_id'],'client ID',r'paper_[0-9a-f]{32}')
        paper_journal._text(order['symbol'],'symbol',r'[A-Z][A-Z0-9.\-]{0,14}')
        paper_journal._date(order['signal_date'])
        if order['side'] not in ('buy','sell'): raise ValueError('Invalid order side.')
        paper_journal._positive_int(order['quantity'],'quantity')
        paper_journal._positive_int(order['filled_qty'],'filled quantity',zero=True)
        paper_journal._positive_int(order['position_before'],'previous position',zero=True)
        paper_journal._decimal(order['limit_price'],'limit price',positive=True)
        if order['filled_qty']>order['quantity']: raise ValueError('Invalid cumulative fill quantity.')
        if order['state']=='unknown':
            if order['order_id'] is not None or order['broker_status'] is not None or order['filled_qty'] or order['position_after'] is not None:
                raise ValueError('Invalid unknown order snapshot.')
        else:
            paper_journal._text(order['order_id'],'order ID',r'[A-Za-z0-9_-]{1,128}')
            if order['broker_status'] not in paper_journal.PENDING|paper_journal.TERMINAL:
                raise ValueError('Invalid saved broker status.')
        if order['filled_qty'] and order['filled_avg_price'] is None:
            raise ValueError('Missing cumulative average price.')
        if order['filled_avg_price'] is not None: paper_journal._decimal(order['filled_avg_price'],'average fill price',positive=True)
        if order['position_after'] is not None: paper_journal._positive_int(order['position_after'],'position after',zero=True)


def build_report(session):
    """Build a local snapshot report, not a broker-authenticated performance audit."""
    rows=_store(session).read_all()
    for row in rows:
        _validate_payload(session,row['payload'])
        interval=row['payload']['account_read']
        if interval is not None and datetime.fromisoformat(interval['completed_at'])>datetime.fromisoformat(row['observed_at']):
            raise ValueError('Account timestamp is later than the stored observation.')
    valid=[row for row in rows if row['payload']['account'] is not None]
    last=rows[-1] if rows else None
    latest=valid[-1] if valid else None
    peak=None; worst=Decimal(0); longest_gap=0; prior=None
    for row in valid:
        equity=Decimal(row['payload']['account']['equity'])
        peak=equity if peak is None else max(peak,equity)
        if peak: worst=max(worst,(peak-equity)/peak*100)
        stamp=datetime.fromisoformat(row['payload']['account_read']['completed_at'])
        if prior is not None: longest_gap=max(longest_gap,(stamp-prior).total_seconds())
        prior=stamp
    metrics={'observations':len(rows),'account_snapshots':len(valid),
             'failed_refreshes':sum(not row['payload']['refresh_ok'] for row in rows),
             'first_account_observation':valid[0]['payload']['account_read']['completed_at'] if valid else None,
             'account_read_started_at':latest['payload']['account_read']['started_at'] if latest else None,
             'account_as_of':latest['payload']['account_read']['completed_at'] if latest else None,
             'last_equity':latest['payload']['account']['equity'] if latest else None,
             'account_equity_change':str(Decimal(latest['payload']['account']['equity'])-Decimal(session['baseline'])) if latest else None,
             'sampled_drawdown_percent':str(worst.quantize(Decimal('0.01'),rounding=ROUND_HALF_EVEN)) if valid and peak else None,
             'largest_observed_gap_seconds':longest_gap}
    return {'format_version':1,'kind':'paper_monitor_snapshot_report',
            'created_at_utc':datetime.now(timezone.utc).isoformat(),
            'session':session,'metrics':metrics,'latest_observation':last,'observations':rows,'notice':NOTICE}


def format_report(report):
    metrics=report['metrics']; last=report['latest_observation']
    lines=['PAPER SESSION MONITOR — no orders sent by monitoring']
    if last is None:
        return '\n\n'.join(lines+['No background snapshots have been recorded yet.',NOTICE])
    payload=last['payload']
    lines.append('Last refresh: '+last['observed_at']+' — '+('account read completed' if payload['refresh_ok'] else 'FAILED; automatic refresh paused'))
    def number(value,prefix='',suffix=''):
        return 'unavailable' if value is None else prefix+str(value)+suffix
    lines.append('Account equity as of: '+number(metrics['account_as_of'])+'\nEquity: '+number(metrics['last_equity'],'$')+
                 '\nChange from fixed session baseline: '+number(metrics['account_equity_change'],'$')+' (account-wide; not verified strategy profit)'+
                 '\nSampled drawdown since first successful observation: '+number(metrics['sampled_drawdown_percent'],suffix='%')+
                 '\nObservations: '+str(metrics['observations'])+'; failed refreshes: '+str(metrics['failed_refreshes'])+
                 '; largest gap between account samples: '+str(metrics['largest_observed_gap_seconds'])+' seconds.')
    if payload['issues']:
        lines.append('ATTENTION\n'+'\n'.join(ISSUES[code] for code in payload['issues']))
    if payload['account'] is not None:
        lines.append('Positions: '+json.dumps(payload['account']['positions'])+'\nBroker open-order count: '+str(payload['account']['open_order_count']))
    if payload['journal'] is not None:
        journal=payload['journal']
        lines.append('New local intents: '+('STOPPED' if journal['stopped'] else 'enabled by the manual pilot')+
                     '\nJournal order-state counts: '+json.dumps(journal['state_counts']))
        for order in journal['recent_orders']:
            lines.append(order['symbol']+' '+order['side']+' '+str(order['quantity'])+' shares; '+order['state']+
                         '; broker status '+str(order['broker_status'])+'\nClient ID: '+order['client_id']+
                         '\nCumulative filled quantity: '+str(order['filled_qty'])+'; average fill price: '+str(order['filled_avg_price']))
    lines.append(NOTICE)
    return '\n\n'.join(lines)
