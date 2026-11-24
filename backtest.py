"""Deterministic daily historical research simulation; never places orders.

Rules are explicitly supplied data, not model-generated Python. Signals use
completed daily closes and simulated fills happen at the next available bar open.
"""
import csv
from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_UP, ROUND_HALF_EVEN
import hashlib
import io
from pathlib import Path
import re


CENT = Decimal('0.01')
BPS = Decimal('10000')
NOTICE = ('Historical simulation only. Signals use completed closes; fills occur at the next '
          'available CSV bar open, which may not be the next market session. Data completeness, '
          'source, adjustments, liquidity and paper fidelity are not verified. Slippage and '
          'fees are illustrative; results do not establish future profitability. No orders are sent.')


def _decimal(value, label, *, positive=False, decimals=6):
    if not isinstance(value,str) or len(value)>40:
        raise ValueError(label+' must be a decimal number written as text.')
    try: amount=Decimal(value)
    except InvalidOperation: raise ValueError(label+' must be a decimal number.') from None
    if (not amount.is_finite() or amount<0 or (positive and not amount) or
        amount>Decimal('1000000000000') or amount.as_tuple().exponent < -decimals):
        raise ValueError(label+' is outside the supported range or precision.')
    return amount


def sma_rules(short_window,long_window):
    """Convenience configuration using explicitly supplied close-SMA windows."""
    if type(short_window) is not int or type(long_window) is not int or not 1<=short_window<long_window<=10000:
        raise ValueError('Enter whole-number windows with 1 ≤ short < long ≤ 10,000.')
    return {'features':[{'id':'short','kind':'sma','window':short_window},
                        {'id':'long','kind':'sma','window':long_window}],
            'entry':{'combine':'all','conditions':[{'left':'short','operator':'above','right':'long'}]},
            'exit':{'combine':'all','conditions':[{'left':'short','operator':'below','right':'long'}]}}


def _rules(raw):
    if not isinstance(raw,dict) or set(raw)!={'features','entry','exit'}:
        raise ValueError('Rules must contain only features, entry and exit.')
    raw=deepcopy(raw)
    features=raw['features']
    if not isinstance(features,list) or not 1<=len(features)<=20:
        raise ValueError('Choose 1 to 20 features.')
    known={}
    for feature in features:
        if not isinstance(feature,dict) or set(feature)!={'id','kind','window'}:
            raise ValueError('Each feature needs an id, kind and window.')
        ident,kind,window=feature['id'],feature['kind'],feature['window']
        if not isinstance(ident,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,39}',ident) or ident in known:
            raise ValueError('Feature IDs must be unique lowercase identifiers.')
        if kind=='close':
            if window is not None: raise ValueError('Close cannot have a window.')
        elif kind=='sma':
            if type(window) is not int or not 1<=window<=10000: raise ValueError('SMA requires a whole-number window from 1 to 10,000.')
        else: raise ValueError('Only close and close-SMA features are supported.')
        known[ident]=feature
    used=set()
    for action in ('entry','exit'):
        rule=raw[action]
        if not isinstance(rule,dict) or set(rule)!={'combine','conditions'} or rule['combine'] not in ('all','any'):
            raise ValueError('Each rule needs all/any and explicit conditions.')
        conditions=rule['conditions']
        if not isinstance(conditions,list) or not 1<=len(conditions)<=20: raise ValueError('Each rule needs 1 to 20 conditions.')
        for condition in conditions:
            if not isinstance(condition,dict) or set(condition)!={'left','operator','right'}:
                raise ValueError('Each condition needs left, operator and right.')
            left,right=condition['left'],condition['right']
            if not isinstance(left,str) or left not in known or condition['operator'] not in ('above','below'):
                raise ValueError('Conditions need a known feature and above/below operator.')
            used.add(left)
            if isinstance(right,str) and right in known:
                used.add(right)
            elif isinstance(right,dict) and set(right)=={'value'}:
                _decimal(right['value'],'Comparison value')
            else: raise ValueError('A comparison needs a known right feature or explicit decimal value.')
    if used!=set(known): raise ValueError('Every configured feature must be used.')
    return raw


def validate_rules(rules):
    """Validate and copy a declarative rule proposal without running it."""
    return _rules(rules)


def _load_csv(path):
    path=Path(path)
    if path.stat().st_size>50_000_000: raise ValueError('CSV exceeds the 50 MB limit.')
    raw=path.read_bytes()
    if len(raw)>50_000_000: raise ValueError('CSV exceeds the 50 MB limit.')
    digest=hashlib.sha256(raw).hexdigest()
    try: text=raw.decode('utf-8-sig')
    except UnicodeDecodeError: raise ValueError('CSV must use UTF-8 encoding.') from None
    reader=csv.DictReader(io.StringIO(text,newline=''))
    if reader.fieldnames!=['date','open','high','low','close','volume']:
        raise ValueError('CSV columns must be date,open,high,low,close,volume in that order.')
    bars=[]
    for row in reader:
        if len(bars)>=100000: raise ValueError('CSV exceeds 100,000 rows.')
        if None in row or any(v is None for v in row.values()): raise ValueError('CSV row has missing or extra fields.')
        try: day=date.fromisoformat(row['date'])
        except (ValueError,TypeError): raise ValueError('CSV dates must use YYYY-MM-DD.') from None
        if day.isoformat()!=row['date'] or (bars and day<=bars[-1]['date']):
            raise ValueError('CSV dates must be unique and chronological.')
        prices={key:_decimal(row[key],key,positive=True) for key in ('open','high','low','close')}
        if prices['high']<max(prices.values()) or prices['low']>min(prices.values()): raise ValueError('CSV contains inconsistent high/low prices.')
        if not re.fullmatch(r'[0-9]{1,15}',row['volume']) or int(row['volume'])<=0: raise ValueError('CSV volume must be a positive whole number.')
        bars.append({'date':day,**prices,'volume':int(row['volume'])})
    if len(bars)<2: raise ValueError('CSV must contain at least two daily bars.')
    return bars,digest


def run_backtest(csv_path,rules,*,starting_cash,fee_bps,slippage_bps):
    """Run explicit reviewed rules over a CSV without executing generated code."""
    rules=_rules(rules)
    initial=_decimal(starting_cash,'Starting cash',positive=True,decimals=2)
    for label,value in (('fee_bps',fee_bps),('slippage_bps',slippage_bps)):
        if type(value) is not int or not 0<=value<=1000: raise ValueError(label+' must be a whole number from 0 to 1,000.')
    bars,digest=_load_csv(csv_path)
    if sum((f['window'] or 1)*len(bars) for f in rules['features'])>5_000_000:
        raise ValueError('The rules and data exceed the work limit.')
    fee_rate=Decimal(fee_bps)/BPS; slip=Decimal(slippage_bps)/BPS
    cash=initial; shares=0; target=0; pending=None; closes=[]; fills=[]; equity=[]; skipped=0
    for bar in bars:
        day=bar['date']
        if pending is not None:
            signal_day,desired=pending
            if desired==1 and shares==0:
                price=(bar['open']*(1+slip)).quantize(CENT,rounding=ROUND_UP)
                quantity=int(cash/(price*(1+fee_rate)))
                while quantity>0:
                    fee=(price*quantity*fee_rate).quantize(CENT,rounding=ROUND_UP)
                    if price*quantity+fee<=cash: break
                    quantity-=1
                if quantity:
                    cash-=price*quantity+fee; shares=quantity
                    fills.append({'signal_date':signal_day.isoformat(),'execution_date':day.isoformat(),'side':'buy',
                                  'shares':quantity,'price':str(price),'fee':str(fee)})
                else: skipped+=1
            elif desired==0 and shares:
                price=(bar['open']*(1-slip)).quantize(CENT,rounding=ROUND_DOWN)
                if price<=0: raise ValueError('Slippage makes simulated sell price nonpositive.')
                fee=(price*shares*fee_rate).quantize(CENT,rounding=ROUND_UP)
                cash+=price*shares-fee
                fills.append({'signal_date':signal_day.isoformat(),'execution_date':day.isoformat(),'side':'sell',
                              'shares':shares,'price':str(price),'fee':str(fee)})
                shares=0
        value=(cash+bar['close']*shares).quantize(CENT,rounding=ROUND_HALF_EVEN)
        equity.append({'date':day.isoformat(),'equity':str(value),'cash':str(cash),'shares':shares})
        closes.append(bar['close']); values={}
        for feature in rules['features']:
            window=feature['window']
            values[feature['id']]=bar['close'] if feature['kind']=='close' else (sum(closes[-window:],Decimal(0))/window if len(closes)>=window else None)
        if any(v is None for v in values.values()): pending=None; continue
        def matches(rule):
            decisions=[]
            for condition in rule['conditions']:
                right=values[condition['right']] if isinstance(condition['right'],str) else _decimal(condition['right']['value'],'Comparison value')
                left=values[condition['left']]
                decisions.append(left>right if condition['operator']=='above' else left<right)
            return all(decisions) if rule['combine']=='all' else any(decisions)
        enter,exit_=matches(rules['entry']),matches(rules['exit'])
        if enter and exit_: raise ValueError('Entry and exit conditions conflict on '+day.isoformat()+'.')
        if enter: target=1
        if exit_: target=0
        pending=(day,target)
    if hashlib.sha256(Path(csv_path).read_bytes()).hexdigest()!=digest:
        raise ValueError('CSV changed during the backtest; no result was returned.')
    ending=Decimal(equity[-1]['equity']); peak=initial; worst=Decimal(0)
    for row in equity:
        value=Decimal(row['equity']); peak=max(peak,value)
        if peak: worst=max(worst,(peak-value)/peak*100)
    return {'start_date':bars[0]['date'].isoformat(),'end_date':bars[-1]['date'].isoformat(),
            'sessions':len(bars),'starting_cash':str(initial),'ending_cash':str(cash),'ending_equity':str(ending),
            'ending_shares':shares,'net_profit':str(ending-initial),
            'return_percent':str(((ending-initial)/initial*100).quantize(CENT,rounding=ROUND_HALF_EVEN)),
            'max_drawdown_percent':str(worst.quantize(CENT,rounding=ROUND_HALF_EVEN)),
            'fees':str(sum((Decimal(row['fee']) for row in fills),Decimal(0))),
            'fills':fills,'equity':equity,'unfilled_final_signal':pending is not None,
            'skipped_buy_fills':skipped,'csv_sha256':digest,'rules':rules,'notice':NOTICE}
