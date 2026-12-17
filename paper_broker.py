"""Explicit Alpaca paper transport; no live endpoint, scheduler or retries.

This client is a transport, not an approval or risk engine. Snapshots are made
using separate requests and cannot establish atomic account state.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
import time
import threading
import uuid
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

PAPER = 'https://paper-api.alpaca.markets'
DATA = 'https://data.alpaca.markets'
MAX_BYTES = 2_000_000
MAX_FUTURE_SKEW_SECONDS = 2
MAX_MARKET_DATA_AGE_SECONDS = 10
STATUSES = frozenset(('accepted','pending_new','new','partially_filled','filled',
    'done_for_day','canceled','expired','replaced','pending_cancel','pending_replace',
    'accepted_for_bidding','stopped','rejected','suspended','calculated'))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _symbol(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,23}',value):
        raise ValueError('Invalid stock symbol.')
    return value


def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value):
        raise ValueError('Invalid client order ID.')
    return value


def _number(value, *, nonnegative=False, positive=False, whole=False, cents=False):
    if not isinstance(value,(str,int,Decimal)) or isinstance(value,bool) or len(str(value))>100:
        raise ValueError('Invalid numeric value.')
    try:
        result=Decimal(value)
    except (InvalidOperation,ValueError):
        raise ValueError('Invalid numeric value.') from None
    if not result.is_finite() or abs(result)>Decimal('1000000000000000'):
        raise ValueError('Invalid numeric value.')
    if (nonnegative and result<0) or (positive and result<=0) or (whole and result!=result.to_integral_value()):
        raise ValueError('Invalid numeric value.')
    if cents and (result<Decimal('0.01') or result*100!=(result*100).to_integral_value()):
        raise ValueError('Invalid price precision.')
    return result


def _stamp(value):
    if not isinstance(value,str): raise ValueError('Invalid timestamp.')
    try: result=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError: raise ValueError('Invalid timestamp.') from None
    if result.tzinfo is None or result.utcoffset() is None: raise ValueError('Invalid timestamp.')
    return result.astimezone(timezone.utc)


class PaperBroker:
    def __init__(self,key,secret,*,_opener=None,_now=None):
        for item in (key,secret):
            if not isinstance(item,str) or not item or len(item)>512 or not all(33<=ord(c)<=126 for c in item):
                raise ValueError('Enter paper credentials without spaces or hidden characters.')
        if not key.startswith('PK'): raise ValueError('Use a paper API key beginning with PK.')
        self.__key=key
        self.__secret=secret
        self.__opener=_opener if _opener is not None else build_opener(ProxyHandler({}),_NoRedirect())
        self.__now=_now if _now is not None else lambda: datetime.now(timezone.utc)

    def observer(self):
        """Create an independently budgeted GET-only view for monitoring."""
        return PaperObserver(self.__key,self.__secret,_opener=self.__opener,_now=self.__now)

    def _request_timeout(self):
        return 15

    def _request(self,base,path,*,payload=None):
        headers={'APCA-API-KEY-ID':self.__key,'APCA-API-SECRET-KEY':self.__secret,'Accept':'application/json'}
        if payload is not None: headers['Content-Type']='application/json'
        req=Request(base+path,headers=headers,method='POST' if payload is not None else 'GET',
                    data=json.dumps(payload).encode('utf-8') if payload is not None else None)
        try:
            with self.__opener.open(req,timeout=self._request_timeout()) as response:
                if response.status not in ((200,201) if payload is not None else (200,)):
                    raise ValueError('Unexpected response.')
                raw=response.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES: raise ValueError('Oversized response.')
            return json.loads(raw,parse_float=Decimal)
        except Exception:
            raise ValueError('Paper service request failed or returned invalid data.') from None

    def account_snapshot(self):
        """Read account, positions and open orders even while the market is closed.

        Blocked or inactive state is returned for reconciliation, not approval.
        The three requests are bounded in duration and are not an atomic snapshot.
        """
        started=time.monotonic()
        account=self._request(PAPER,'/v2/account')
        positions=self._request(PAPER,'/v2/positions')
        orders=self._request(PAPER,'/v2/orders?status=open&limit=500&direction=asc')
        try:
            if not isinstance(account,dict): raise ValueError('Invalid account.')
            account_id=account['id']
            if not isinstance(account_id,str) or str(uuid.UUID(account_id))!=account_id.lower():
                raise ValueError('Invalid account ID.')
            status=account['status']; currency=account['currency']
            if not isinstance(status,str) or not re.fullmatch(r'[A-Z_]{1,100}',status):
                raise ValueError('Invalid account status.')
            if not isinstance(currency,str) or not re.fullmatch(r'[A-Z]{3}',currency):
                raise ValueError('Invalid account currency.')
            names=('trading_blocked','account_blocked','trade_suspended_by_user')
            if any(type(account.get(name)) is not bool for name in names):
                raise ValueError('Invalid account restrictions.')
            if not isinstance(positions,list) or len(positions)>1000 or not isinstance(orders,list) or len(orders)>=500:
                raise ValueError('Incomplete account position or order list.')
            result_positions=[]; seen=set()
            for row in positions:
                if not isinstance(row,dict): raise ValueError('Invalid position.')
                ticker=_symbol(row['symbol'])
                if ticker in seen: raise ValueError('Duplicate position.')
                seen.add(ticker)
                if row.get('side')!='long': raise ValueError('Only explicitly long positions are supported.')
                result_positions.append({'symbol':ticker,'quantity':str(_number(row['qty'],nonnegative=True,whole=True))})
            elapsed=time.monotonic()-started
            if not 0<=elapsed<=10: raise ValueError('Account snapshot took too long.')
            return {'account_id':account_id,'status':status,'currency':currency,
                **{name:account[name] for name in names},'blocked':any(account[name] for name in names),
                'equity':str(_number(account['equity'],nonnegative=True)),
                'cash':str(_number(account['cash'],nonnegative=True)),
                'buying_power':str(_number(account['buying_power'],nonnegative=True)),
                'positions':result_positions,'open_order_count':len(orders),
                'notice':'Separate requests; account data may change between reads.'}
        except (KeyError,TypeError,InvalidOperation):
            raise ValueError('Paper account response is incomplete.') from None

    def snapshot(self,symbol):
        symbol=_symbol(symbol)
        started=time.monotonic()
        account=self.account_snapshot()
        clock=self._request(PAPER,'/v2/clock')
        asset=self._request(PAPER,'/v2/assets/'+quote(symbol,safe=''))
        quote_data=self._request(DATA,'/v2/stocks/'+quote(symbol,safe='')+'/quotes/latest?feed=iex')
        try:
            if not all(isinstance(v,dict) for v in (clock,asset,quote_data)):
                raise ValueError('Invalid response.')
            if account['status']!='ACTIVE' or account['currency']!='USD':
                raise ValueError('Paper account is not active in USD.')
            if account['blocked']:
                raise ValueError('Paper account is blocked or account state is unknown.')
            if (asset.get('symbol')!=symbol or asset.get('status')!='active' or asset.get('class')!='us_equity'
                or asset.get('tradable') is not True):
                raise ValueError('Asset is not an active tradable U.S. equity.')
            if type(clock.get('is_open')) is not bool: raise ValueError('Invalid market clock.')
            now=self.__now()
            if not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None:
                raise ValueError('Invalid local clock.')
            now=now.astimezone(timezone.utc)
            clock_time=_stamp(clock['timestamp'])
            quote_row=quote_data['quote']
            if quote_data.get('symbol')!=symbol or not isinstance(quote_row,dict): raise ValueError('Invalid quote.')
            quote_time=_stamp(quote_row['t'])
            for source, stamp in (('market clock', clock_time), ('IEX quote', quote_time)):
                age=(now-stamp).total_seconds()
                label=source[0].upper()+source[1:]
                if age < -MAX_FUTURE_SKEW_SECONDS:
                    raise ValueError(f'{label} is {abs(age):.1f} seconds ahead of this computer. Check Windows date and time synchronization.')
                if age > MAX_MARKET_DATA_AGE_SECONDS:
                    raise ValueError(f'{label} is stale ({age:.0f} seconds old). Check outstanding paper orders; wait for fresh market data before another paper check.')
            bid=_number(quote_row['bp'],positive=True,cents=True)
            ask=_number(quote_row['ap'],positive=True,cents=True)
            if bid>ask: raise ValueError('Crossed quote is invalid.')
            elapsed=time.monotonic()-started
            if not 0<=elapsed<=10: raise ValueError('Paper snapshot took too long.')
            return {'account_id':account['account_id'],'status':'ACTIVE','blocked':False,'currency':'USD',
                'equity':account['equity'],'cash':account['cash'],'buying_power':account['buying_power'],
                'positions':account['positions'],'open_order_count':account['open_order_count'],
                'is_open':clock['is_open'],'clock_timestamp':clock_time.isoformat(),
                'quote':{'bid':str(bid),'ask':str(ask),'timestamp':quote_time.isoformat()},
                'notice':'Separate requests; account and market data may change between reads.'}
        except (KeyError,TypeError,InvalidOperation):
            raise ValueError('Paper account or quote response is incomplete.') from None

    @staticmethod
    def _order(body,client_id,expected=None):
        if not isinstance(body,dict) or body.get('client_order_id')!=client_id: raise ValueError('Invalid order.')
        order_id=body.get('id')
        if not isinstance(order_id,str) or not re.fullmatch(r'[A-Za-z0-9-]{1,128}',order_id): raise ValueError('Invalid order.')
        symbol=_symbol(body['symbol']); side=body['side']
        if side not in ('buy','sell') or body['type']!='limit' or body['time_in_force']!='day': raise ValueError('Invalid order.')
        if body.get('extended_hours') is not False: raise ValueError('Invalid order.')
        quantity=_number(body['qty'],positive=True,whole=True)
        if quantity>1_000_000: raise ValueError('Invalid order.')
        limit=_number(body['limit_price'],positive=True,cents=True)
        filled=_number(body['filled_qty'],nonnegative=True,whole=True)
        if filled>quantity: raise ValueError('Invalid order.')
        average=body.get('filled_avg_price')
        if filled>0 and average is None: raise ValueError('Invalid order.')
        if average is not None: average=str(_number(average,positive=True))
        status=body['status']
        if status not in STATUSES: raise ValueError('Invalid order.')
        if status=='filled' and filled!=quantity: raise ValueError('Invalid order fill state.')
        if status=='partially_filled' and not (0<filled<quantity): raise ValueError('Invalid order fill state.')
        if status in ('accepted','pending_new','new') and filled!=0: raise ValueError('Invalid order fill state.')
        if expected is not None and (symbol,side,quantity,limit)!=(expected['symbol'],expected['side'],Decimal(expected['qty']),Decimal(expected['limit_price'])):
            raise ValueError('Order did not match request.')
        return {'outcome':'known','order_id':order_id,'client_order_id':client_id,'symbol':symbol,
                'side':side,'quantity':str(quantity),'limit_price':str(limit),'status':status,
                'filled_quantity':str(filled),'filled_avg_price':average}

    def submit_limit(self,symbol,side,quantity,limit_price,client_order_id):
        symbol=_symbol(symbol); client_id=_id(client_order_id)
        if side not in ('buy','sell') or type(quantity) is not int or not 1<=quantity<=1_000_000:
            raise ValueError('Invalid order request.')
        limit=_number(limit_price,positive=True,cents=True)
        payload={'symbol':symbol,'side':side,'qty':str(quantity),'type':'limit','time_in_force':'day',
                 'limit_price':str(limit),'extended_hours':False,'client_order_id':client_id}
        try:
            return self._order(self._request(PAPER,'/v2/orders',payload=payload),client_id,payload)
        except Exception:
            return {'outcome':'unknown','client_order_id':client_id,
                    'note':'Order outcome is unknown; do not resubmit. Reconcile by client order ID.'}

    def lookup(self,client_order_id):
        client_id=_id(client_order_id)
        try:
            body=self._request(PAPER,'/v2/orders:by_client_order_id?'+urlencode({'client_order_id':client_id}))
            return self._order(body,client_id)
        except Exception:
            return {'outcome':'unknown','client_order_id':client_id,
                    'note':'Order outcome is unknown; do not resubmit. Reconcile by client order ID.'}

    def completed_bars(self,symbol,start_date):
        import paper_market_data
        return paper_market_data.collect(self.__key,self.__secret,symbol=symbol,start_date=start_date,
                                         _opener=self.__opener,_now=self.__now())


class PaperObserver(PaperBroker):
    """GET-only monitor client with a finite per-refresh request/time budget."""
    read_only=True

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._refresh_lock=threading.Lock()
        self._deadline=None
        self._request_count=0

    def begin_refresh(self,seconds=25):
        if type(seconds) not in (int,float) or not 1<=seconds<=30:
            raise ValueError('Monitor network budget must be between 1 and 30 seconds.')
        if not self._refresh_lock.acquire(blocking=False):
            raise ValueError('A refresh is already in progress for this monitor.')
        self._deadline=time.monotonic()+seconds
        self._request_count=0

    def end_refresh(self):
        self._deadline=None
        if self._refresh_lock.locked(): self._refresh_lock.release()

    def _request_timeout(self):
        if self._deadline is None or time.monotonic()>=self._deadline:
            raise ValueError('The monitor network budget expired or was not started.')
        return min(10,self._deadline-time.monotonic())

    def _request(self,base,path,*,payload=None):
        if payload is not None:
            raise ValueError('The paper monitor cannot send orders or other POST requests.')
        if base not in (PAPER,DATA):
            raise ValueError('The paper monitor uses only the fixed paper/data endpoints.')
        self._request_count+=1
        if self._request_count>16:
            raise ValueError('The monitor exceeded its read-request budget.')
        self._request_timeout()
        result=super()._request(base,path)
        self._request_timeout()
        return result

    def submit_limit(self,*args,**kwargs):
        raise ValueError('The paper monitor cannot submit orders.')

    def completed_bars(self,*args,**kwargs):
        raise ValueError('The paper monitor reads account and order state only.')
