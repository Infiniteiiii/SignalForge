"""Read-only IEX daily bars for research preparation; never sends orders."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import time

PAPER='https://paper-api.alpaca.markets'
DATA='https://data.alpaca.markets'
MAX_BYTES=2_000_000
NOTICE=('Read-only IEX bars, not the consolidated market. Today is excluded; prior daily bars may include extended hours and may be corrected. '
        'Raw prices are not adjusted for corporate actions. No orders were sent; this data alone does not authorize trading.')

def bars_digest(bars):
    return hashlib.sha256(json.dumps(bars,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None

def _stamp(value):
    if not isinstance(value,str): raise ValueError('Provider timestamp is invalid.')
    try: result=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError: raise ValueError('Provider timestamp is invalid.') from None
    if result.tzinfo is None or result.utcoffset() is None: raise ValueError('Provider timestamp needs a timezone.')
    return result.astimezone(timezone.utc)

def _day(value):
    try: result=date.fromisoformat(value)
    except (ValueError,TypeError): raise ValueError('Dates must use YYYY-MM-DD.') from None
    if result.isoformat()!=value: raise ValueError('Dates must use YYYY-MM-DD.')
    return result

def collect(key,secret,*,symbol,start_date,_opener=None,_now=None):
    """Collect all IEX daily bars from start through the latest prior session.

    Clock is checked against the local UTC clock, calendar sessions and pages
    must be complete, and unfinished current-New-York-date bars are excluded.
    The optional opener/clock allow offline fakes and never alter endpoints.
    """
    for value in (key,secret):
        if not isinstance(value,str) or not value or len(value)>512 or not all(33<=ord(c)<=126 for c in value):
            raise ValueError('Enter valid paper credentials without spaces or hidden characters.')
    if not key.startswith('PK'): raise ValueError('Use an Alpaca paper API key.')
    if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,23}',symbol): raise ValueError('Enter an uppercase stock symbol.')
    start=_day(start_date)
    try: ny=ZoneInfo('America/New_York')
    except ZoneInfoNotFoundError: raise ValueError('Market timezone data is unavailable. Install the tzdata package.') from None
    local_now=_now if _now is not None else datetime.now(timezone.utc)
    if not isinstance(local_now,datetime) or local_now.tzinfo is None or local_now.utcoffset() is None:
        raise ValueError('A timezone-aware current time is required.')
    local_now=local_now.astimezone(timezone.utc)
    if start>local_now.date() or (local_now.date()-start).days>730:
        raise ValueError('Choose a start date within the previous two years.')
    opener=_opener if _opener is not None else build_opener(ProxyHandler({}),_NoRedirect())
    started=time.monotonic()
    headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret,'Accept':'application/json'}
    def get(url):
        req=Request(url,headers=headers,method='GET')
        try:
            with opener.open(req,timeout=20) as response:
                if response.status!=200: raise ValueError('Market data request failed.')
                raw=response.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES: raise ValueError('Market data response is too large.')
            return json.loads(raw,parse_float=Decimal)
        except (URLError,OSError,TimeoutError): raise ValueError('Could not retrieve paper market data or calendar.') from None
        except (json.JSONDecodeError,UnicodeDecodeError): raise ValueError('Market data returned an invalid response.') from None
    clock=get(PAPER+'/v2/clock')
    if not isinstance(clock,dict) or type(clock.get('is_open')) is not bool: raise ValueError('Paper market clock is invalid.')
    clock_time=_stamp(clock.get('timestamp'))
    if abs((local_now-clock_time).total_seconds())>60: raise ValueError('Local and market clocks differ; cannot assess freshness.')
    today=clock_time.astimezone(ny).date()
    end=today-timedelta(days=1)
    if start>end: raise ValueError('The requested range contains no completed prior sessions.')
    calendar=get(PAPER+'/v2/calendar?'+urlencode({'start':start.isoformat(),'end':end.isoformat()}))
    if not isinstance(calendar,list) or len(calendar)>730: raise ValueError('Market calendar response is invalid.')
    dates=[]
    for item in calendar:
        if not isinstance(item,dict): raise ValueError('Market calendar response is invalid.')
        day=_day(item.get('date'))
        if not start<=day<=end or not re.fullmatch(r'\d{2}:\d{2}',str(item.get('open'))) or not re.fullmatch(r'\d{2}:\d{2}',str(item.get('close'))):
            raise ValueError('Market calendar contains invalid session details.')
        dates.append(day.isoformat())
    if len(dates)<2 or dates!=sorted(set(dates)) or (today-_day(dates[-1])).days>7:
        raise ValueError('Calendar is incomplete or latest completed session is stale.')
    first=datetime.combine(start,datetime.min.time(),tzinfo=ny).astimezone(timezone.utc)
    last=datetime.combine(today,datetime.min.time(),tzinfo=ny).astimezone(timezone.utc)-timedelta(microseconds=1)
    params={'symbols':symbol,'timeframe':'1Day','start':first.isoformat(),'end':last.isoformat(),
            'feed':'iex','adjustment':'raw','limit':'10000','sort':'asc'}
    rows=[]; seen=set()
    for _ in range(100):
        response=get(DATA+'/v2/stocks/bars?'+urlencode(params))
        if not isinstance(response,dict) or not isinstance(response.get('bars'),dict) or set(response['bars'])-{symbol}:
            raise ValueError('Provider bar response is invalid.')
        bars=response['bars'].get(symbol,[])
        if not isinstance(bars,list): raise ValueError('Provider bars are invalid.')
        rows.extend(bars)
        if len(rows)>10000: raise ValueError('Too many bars.')
        if 'next_page_token' not in response: raise ValueError('Provider pagination information is missing.')
        token=response['next_page_token']
        if token is None: break
        if not isinstance(token,str) or not token or token in seen: raise ValueError('Provider pagination is invalid.')
        seen.add(token); params['page_token']=token
    else: raise ValueError('Provider pagination limit reached.')
    result=[]
    for row in rows:
        if not isinstance(row,dict): raise ValueError('Provider bar is invalid.')
        timestamp=_stamp(row.get('t'))
        eastern=timestamp.astimezone(ny)
        if eastern.time()!=datetime.min.time(): raise ValueError('Daily bar has an unexpected timestamp.')
        day=eastern.date().isoformat()
        try:
            values=[Decimal(str(row[k])) for k in ('o','h','l','c')]
            volume=row['v']
        except (InvalidOperation,KeyError,ValueError): raise ValueError('Provider bar values are invalid.') from None
        if (any(not x.is_finite() or x<=0 or x>Decimal('1000000000000') or x.as_tuple().exponent < -6 for x in values)
            or values[1]<max(values) or values[2]>min(values) or type(volume) is not int or volume<=0):
            raise ValueError('Provider bar prices or volume are invalid.')
        result.append({'date':day,'open':str(values[0]),'high':str(values[1]),'low':str(values[2]),'close':str(values[3]),'volume':volume})
    if [row['date'] for row in result]!=dates: raise ValueError('Daily bars are missing, duplicate, stale or outside the completed-session calendar.')
    if time.monotonic()-started>60: raise ValueError('Data collection took too long; repeat the request.')
    digest=bars_digest(result)
    return {'symbol':symbol,'bars':result,'captured_at':clock_time.isoformat(),
            'last_completed_session':dates[-1],'feed':'iex','bars_sha256':digest,'notice':NOTICE}
