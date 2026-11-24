"""Read-only saved-strategy preview using supplied snapshots; never sends orders."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

import backtest
import saved_run

NOTICE=('Read-only preview only: no order was sent and no risk limit is enforced. '
        'Account data arrives in separate requests; account identity, user-supplied '
        'daily baseline and symbol-to-paper mapping are unverified. The reference '
        'price is the last historical close, not a current quote or executable '
        'price. Earlier signals before the fetched history are not reconstructed. '
        'A target is reported only after an explicit entry or exit in that history. '
        'Gap, fill price, partial fills and costs can differ materially.')


def _money(value,label,*,positive=False):
    if not isinstance(value,str) or len(value)>40: raise ValueError(label+' must be decimal text.')
    try: result=Decimal(value)
    except InvalidOperation: raise ValueError(label+' is invalid.') from None
    if not result.is_finite() or result<0 or (positive and not result) or result>Decimal('1000000000000') or result.as_tuple().exponent < -6:
        raise ValueError(label+' is outside supported bounds.')
    return result


def _shares(value,label,*,zero=False):
    if type(value) is not int or not (0 if zero else 1)<=value<=1_000_000:
        raise ValueError(label+' must be a bounded whole number.')
    return value


def _time(value,label):
    if not isinstance(value,str): raise ValueError(label+' must include a timezone.')
    try: dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError: raise ValueError(label+' must be a timestamp.') from None
    if dt.tzinfo is None or dt.utcoffset() is None: raise ValueError(label+' must include a timezone.')
    return dt.astimezone(timezone.utc)


def latest_signal(bars,rules):
    """Evaluate completed close features, preserving flat/long on equality.

    Caller supplies complete chronological bars; this function verifies shape,
    not the exchange calendar, corporate actions or data provenance.
    """
    rules=backtest.validate_rules(rules)
    if not isinstance(bars,list) or not 2<=len(bars)<=100000: raise ValueError('At least two completed bars are required.')
    if sum((f['window'] or 1)*len(bars) for f in rules['features'])>5_000_000: raise ValueError('The signal calculation exceeds the work limit.')
    closes=[]; prior=None; target=None; ready=False
    for row in bars:
        if not isinstance(row,dict) or set(row)!={'date','open','high','low','close','volume'}: raise ValueError('Completed-bar fields are invalid.')
        try: day=date.fromisoformat(row['date'])
        except (ValueError,TypeError): raise ValueError('Completed-bar date is invalid.') from None
        if day.isoformat()!=row['date'] or (prior and day<=prior): raise ValueError('Completed bars must be unique and chronological.')
        prior=day
        values={name:_money(row[name],name,positive=True) for name in ('open','high','low','close')}
        if values['high']<max(values.values()) or values['low']>min(values.values()): raise ValueError('Completed bar has inconsistent prices.')
        if type(row['volume']) is not int or not 0<row['volume']<10**15: raise ValueError('Completed bar has invalid volume.')
        closes.append(values['close']); features={}
        for feature in rules['features']:
            w=feature['window']
            features[feature['id']]=values['close'] if feature['kind']=='close' else (sum(closes[-w:],Decimal(0))/w if len(closes)>=w else None)
        if any(v is None for v in features.values()): ready=False; continue
        def matches(rule):
            decisions=[]
            for condition in rule['conditions']:
                right=features[condition['right']] if isinstance(condition['right'],str) else _money(condition['right']['value'],'Threshold')
                left=features[condition['left']]
                decisions.append(left>right if condition['operator']=='above' else left<right)
            return all(decisions) if rule['combine']=='all' else any(decisions)
        enter,exit_=matches(rules['entry']),matches(rules['exit'])
        if enter and exit_: raise ValueError('Entry and exit conditions conflict on '+day.isoformat()+'.')
        if enter: target=1
        if exit_: target=0
        ready=True
    if not ready: raise ValueError('Not enough complete bars for the saved rule windows.')
    if target is None: raise ValueError('The fetched history contains no decisive entry or exit; the target is unknown.')
    return {'session':prior.isoformat(),'target':'long' if target else 'flat','last_close':str(closes[-1])}


def preview_saved_run(run_path,market,account,limits,*,quantity,baseline_equity,now):
    """Preview a saved rule target and indicative checks; never authorize trading."""
    run=saved_run.load_run(run_path)
    moment=_time(now,'Preview time')
    if not isinstance(market,dict) or market.get('feed')!='iex': raise ValueError('A completed IEX market-data snapshot is required.')
    symbol=market.get('symbol')
    if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}',symbol): raise ValueError('Market symbol is invalid.')
    for raw,label in ((market.get('captured_at'),'Market data'),(account.get('observed_at') if isinstance(account,dict) else None,'Account snapshot')):
        age=(moment-_time(raw,label)).total_seconds()
        if age<0 or age>60: raise ValueError(label+' is stale or future-dated.')
    bars=market.get('bars')
    try: digest=hashlib.sha256(json.dumps(bars,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()
    except (TypeError,ValueError): raise ValueError('Market bars are invalid.') from None
    if digest!=market.get('bars_sha256'): raise ValueError('Market bars changed since collection.')
    signal=latest_signal(bars,run['record']['simulation']['rules'])
    if signal['session']!=market.get('last_completed_session'): raise ValueError('The latest completed bar is missing or inconsistent.')
    if not isinstance(account,dict) or account.get('status')!='ACTIVE' or account.get('trading_blocked') is not False:
        raise ValueError('The account must be explicitly active and unblocked.')
    if type(account.get('open_order_count')) is not int or account['open_order_count']!=0:
        raise ValueError('Open or unknown orders require reconciliation before preview.')
    if not isinstance(account.get('positions'),list): raise ValueError('Positions are missing.')
    position=0; seen=set()
    for row in account['positions']:
        if not isinstance(row,dict) or not isinstance(row.get('symbol'),str): raise ValueError('Position data is invalid.')
        if row['symbol'] in seen: raise ValueError('Duplicate positions require reconciliation.')
        seen.add(row['symbol']); shares=_money(row.get('quantity'),'Position')
        if shares!=shares.to_integral_value() or shares>1_000_000: raise ValueError('Only bounded whole-share positions are supported.')
        if row['symbol']!=symbol and shares: raise ValueError('Other positions require reconciliation before preview.')
        if row['symbol']==symbol: position=int(shares)
    if not isinstance(limits,dict) or set(limits)!={'max_position_shares','max_order_shares','max_daily_loss'}: raise ValueError('Enter all three explicit limits.')
    max_pos=_shares(limits['max_position_shares'],'Position limit'); max_order=_shares(limits['max_order_shares'],'Order limit')
    if max_order>max_pos: raise ValueError('Order limit cannot exceed position limit.')
    quantity=_shares(quantity,'Preview quantity')
    baseline=_money(baseline_equity,'Daily baseline',positive=True); loss_limit=_money(limits['max_daily_loss'],'Daily loss limit',positive=True)
    equity=_money(account.get('equity'),'Account equity'); cash=_money(account.get('cash'),'Cash'); buying=_money(account.get('buying_power'),'Buying power')
    price=_money(signal['last_close'],'Historical close',positive=True); loss=max(Decimal(0),baseline-equity)
    side='buy' if signal['target']=='long' and position==0 else ('sell' if signal['target']=='flat' and position>0 else 'none')
    qty=0 if side=='none' else (min(quantity,position) if side=='sell' else quantity)
    reasons=[]
    if position>max_pos: reasons.append('Current position exceeds the entered limit.')
    if qty>max_order: reasons.append('Quantity exceeds the entered order limit.')
    if side=='buy' and position+qty>max_pos: reasons.append('Position would exceed the entered limit.')
    if loss>=loss_limit: reasons.append('Entered daily loss limit has been reached.')
    if side=='buy' and (price*qty>cash or price*qty>buying): reasons.append('Indicative cost exceeds cash or buying power.')
    if saved_run.load_run(run_path)!=run: raise ValueError('The saved run or source changed during preview.')
    return {'symbol':symbol,'session':signal['session'],'target':signal['target'],
            'current_shares':position,'preview_side':side,'preview_quantity':qty,
            'reference_close':str(price),'estimated_notional':str(price*qty),'stated_daily_loss':str(loss),
            'checks_passed':not reasons,'reasons':reasons,'run_sha256':run['run_sha256'],'notice':NOTICE}
