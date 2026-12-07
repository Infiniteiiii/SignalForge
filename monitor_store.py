"""Bounded local paper-session observation storage; no broker access.

Snapshots are caller-supplied and locally editable. Checks detect malformed or
changed bindings, not authenticity or financial correctness.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re
import sqlite3
import uuid

MAX_OBSERVATIONS=50_000
MAX_PAYLOAD_BYTES=1_000_000
MAX_TOTAL_BYTES=64_000_000
VERSION=1
_META_SQL=('CREATE TABLE metadata (id INTEGER PRIMARY KEY CHECK(id=1), account_id TEXT NOT NULL, '
           'validation_sha256 TEXT NOT NULL, baseline TEXT NOT NULL)')
_ROWS_SQL=('CREATE TABLE observations (id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, payload TEXT NOT NULL)')
_FORBIDDEN={'key','api_key','api_secret','secret','secret_key','password','token','access_token',
            'refresh_token','authorization','credentials','credential','headers','auth'}


def _account(value):
    if not isinstance(value,str): raise ValueError('Account ID must be a canonical UUID.')
    try: canonical=str(uuid.UUID(value))
    except (ValueError,AttributeError): raise ValueError('Account ID must be a canonical UUID.') from None
    if value!=canonical: raise ValueError('Account ID must be a canonical lowercase UUID.')
    return value


def _digest(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{64}',value):
        raise ValueError('Validation digest must be a lowercase SHA-256.')
    return value


def _baseline(value):
    if not isinstance(value,str) or len(value)>40: raise ValueError('Baseline must be positive decimal text.')
    try: number=Decimal(value)
    except InvalidOperation: raise ValueError('Baseline must be positive decimal text.') from None
    if not number.is_finite() or number<=0 or number>Decimal('1000000000000000') or number.as_tuple().exponent < -6:
        raise ValueError('Baseline is outside supported bounds.')
    result=format(number,'f')
    if '.' in result: result=result.rstrip('0').rstrip('.')
    return result


def _timestamp(value):
    if not isinstance(value,str) or len(value)>40: raise ValueError('Observation time must be an ISO UTC timestamp.')
    try: result=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError: raise ValueError('Observation time must be an ISO UTC timestamp.') from None
    if result.tzinfo is None or result.utcoffset() is None or result.utcoffset().total_seconds()!=0:
        raise ValueError('Observation time must explicitly be in UTC.')
    return result.astimezone(timezone.utc).isoformat()


def _payload(value):
    if not isinstance(value,dict): raise ValueError('Observation payload must be a JSON object.')
    count=0
    def check(item,depth):
        nonlocal count
        count+=1
        if count>100_000 or depth>40: raise ValueError('Observation payload is too complex.')
        if isinstance(item,dict):
            for key,part in item.items():
                if not isinstance(key,str) or not key or len(key)>200: raise ValueError('Observation fields must be bounded text keys.')
                normalized=key.lower().replace('-','_')
                if normalized in _FORBIDDEN or any(word in normalized for word in ('api_key','apikey','secret','password','credential','authorization','access_token','refresh_token')):
                    raise ValueError('Credentials cannot be stored in observations.')
                check(part,depth+1)
        elif isinstance(item,list):
            for part in item: check(part,depth+1)
        elif type(item) is float:
            if not math.isfinite(item): raise ValueError('Observation numbers must be finite.')
        elif type(item) not in (str,int,bool,type(None)):
            raise ValueError('Observation payload may contain JSON values only.')
    check(value,0)
    try: text=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False)
    except (TypeError,ValueError,RecursionError): raise ValueError('Observation payload is invalid.') from None
    if len(text.encode('utf-8'))>MAX_PAYLOAD_BYTES: raise ValueError('Observation payload exceeds the size limit.')
    return text


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('Stored observation contains duplicate fields.')
        result[key]=value
    return result


def _not_link(path):
    if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):
        raise ValueError('Monitor database path cannot be a link.')


@contextmanager
def _connect(path):
    path=Path(path); _not_link(path)
    try: db=sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True,timeout=5,isolation_level=None)
    except sqlite3.DatabaseError: raise ValueError('Could not open the monitor database.') from None
    try:
        db.execute('PRAGMA busy_timeout=5000')
        db.execute('PRAGMA synchronous=FULL')
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,MAX_PAYLOAD_BYTES+65536)
        yield db
    except sqlite3.DatabaseError:
        raise ValueError('The monitor database is invalid or unavailable.') from None
    finally: db.close()


def _check(db,account,digest,baseline):
    if db.execute('PRAGMA user_version').fetchone()[0]!=VERSION:
        raise ValueError('Unsupported monitor database version.')
    rows=db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    if dict(rows)!={'metadata':_META_SQL,'observations':_ROWS_SQL}:
        raise ValueError('Invalid monitor database schema.')
    metadata=db.execute('SELECT id,account_id,validation_sha256,baseline FROM metadata LIMIT 2').fetchall()
    if len(metadata)!=1 or metadata[0]!=(1,account,digest,baseline):
        raise ValueError('Monitor account, validation or baseline does not match.')


def _rows(db):
    count=0;total=0;previous=None
    cursor=db.execute('SELECT id,observed_at,payload FROM observations ORDER BY id LIMIT ?', (MAX_OBSERVATIONS+1,))
    for ident,stamp,raw in cursor:
        if count>=MAX_OBSERVATIONS: raise ValueError('Monitor observation limit exceeded.')
        if type(ident) is not int or ident!=count+1: raise ValueError('Monitor observation sequence is invalid.')
        canonical=_timestamp(stamp)
        if canonical!=stamp: raise ValueError('Stored observation timestamp is invalid.')
        moment=datetime.fromisoformat(canonical)
        if previous is not None and moment<previous: raise ValueError('Monitor observation times went backwards.')
        previous=moment
        if not isinstance(raw,str): raise ValueError('Stored observation JSON is invalid.')
        size=len(raw.encode('utf-8'))
        if size>MAX_PAYLOAD_BYTES:
            raise ValueError('Stored observation exceeds the size limit.')
        total+=size
        if total>MAX_TOTAL_BYTES: raise ValueError('Monitor total storage limit exceeded.')
        try: value=json.loads(raw,object_pairs_hook=_pairs,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid number.')))
        except (ValueError,TypeError,RecursionError): raise ValueError('Stored observation JSON is invalid.') from None
        if _payload(value)!=raw: raise ValueError('Stored observation JSON is not canonical.')
        count+=1
        yield {'id':ident,'observed_at':canonical,'payload':value},total


class Store:
    def __init__(self,path,account,digest,baseline):
        self.path=Path(path);self.account_id=account;self.validation_sha256=digest;self.baseline=baseline

    def append(self,observed_at,payload):
        stamp=_timestamp(observed_at); data=_payload(payload)
        with _connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                _check(db,self.account_id,self.validation_sha256,self.baseline)
                count=0;total=0;last=None
                for row,total in _rows(db): count+=1;last=row
                if count>=MAX_OBSERVATIONS: raise ValueError('Monitor observation limit reached.')
                if total+len(data.encode('utf-8'))>MAX_TOTAL_BYTES: raise ValueError('Monitor total storage limit reached.')
                if last and datetime.fromisoformat(stamp)<datetime.fromisoformat(last['observed_at']):
                    raise ValueError('Observation time cannot go backwards.')
                next_id=count+1
                db.execute('INSERT INTO observations (id,observed_at,payload) VALUES(?,?,?)',(next_id,stamp,data))
                db.execute('COMMIT')
                return next_id
            except Exception:
                db.execute('ROLLBACK');raise

    def read_all(self):
        with _connect(self.path) as db:
            db.execute('BEGIN')
            try:
                _check(db,self.account_id,self.validation_sha256,self.baseline)
                rows=[row for row,_ in _rows(db)]
                db.execute('COMMIT')
                return rows
            except Exception:
                db.execute('ROLLBACK');raise


def open_store(path,account_id,validation_sha256,baseline):
    """Exclusively create a store, or verify the existing immutable binding."""
    account=_account(account_id);digest=_digest(validation_sha256);initial=_baseline(baseline)
    path=Path(path);_not_link(path)
    try:
        with path.open('xb'): pass
    except FileExistsError:
        _not_link(path)
    else:
        with _connect(path) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute(_META_SQL);db.execute(_ROWS_SQL)
                db.execute('INSERT INTO metadata VALUES(1,?,?,?)',(account,digest,initial))
                db.execute('PRAGMA user_version='+str(VERSION))
                db.execute('COMMIT')
            except Exception:
                db.execute('ROLLBACK');raise
    store=Store(path,account,digest,initial)
    with _connect(path) as db:
        db.execute('BEGIN')
        try:
            _check(db,account,digest,initial)
            for _ in _rows(db): pass  # Stream validation; never migrate or repair.
            db.execute('COMMIT')
        except Exception:
            db.execute('ROLLBACK');raise
    return store
