"""Durable paper-order intent journal. This module never contacts a broker.

Editable local files are not authentication or trading approval. The caller
must obtain authoritative broker state, enforce risk, and reconcile fills.
"""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sqlite3
import uuid

SCHEMA=1
TERMINAL={'filled','canceled','expired','rejected'}
PENDING={'new','accepted','pending_new','partially_filled','pending_cancel',
         'pending_replace','replaced','done_for_day','stopped','suspended','calculated','accepted_for_bidding'}
STATES={'unknown','pending','partial','terminal_pending','resolved'}


def _text(value,label,pattern):
    if not isinstance(value,str) or not re.fullmatch(pattern,value): raise ValueError('Invalid '+label+'.')
    return value


def _account(value):
    if not isinstance(value,str): raise ValueError('Account ID must be a canonical UUID.')
    try: canonical=str(uuid.UUID(value))
    except (ValueError,AttributeError): raise ValueError('Account ID must be a canonical UUID.') from None
    if value!=canonical: raise ValueError('Account ID must be a canonical lowercase UUID.')
    return value


def _decimal(value,label,*,positive=False):
    if not isinstance(value,str) or len(value)>40: raise ValueError(label+' must be decimal text.')
    try: number=Decimal(value)
    except InvalidOperation: raise ValueError('Invalid '+label+'.') from None
    if not number.is_finite() or number<0 or (positive and not number) or number>Decimal('1000000000000') or number.as_tuple().exponent < -6:
        raise ValueError('Invalid '+label+'.')
    return str(number)


def _positive_int(value,label,*,zero=False):
    if type(value) is not int or value<(0 if zero else 1) or value>1_000_000:
        raise ValueError('Invalid '+label+'.')
    return value


def _limits(value):
    keys={'max_position_shares','max_order_shares','max_order_notional','max_session_loss'}
    if not isinstance(value,dict) or set(value)!=keys: raise ValueError('All four explicit limits are required.')
    result={'max_position_shares':_positive_int(value['max_position_shares'],'position limit'),
            'max_order_shares':_positive_int(value['max_order_shares'],'order limit'),
            'max_order_notional':_decimal(value['max_order_notional'],'notional limit',positive=True),
            'max_session_loss':_decimal(value['max_session_loss'],'session loss limit',positive=True)}
    if result['max_order_shares']>result['max_position_shares']: raise ValueError('Order limit exceeds position limit.')
    return json.dumps(result,sort_keys=True,separators=(',',':'),allow_nan=False)


def _date(value):
    if not isinstance(value,str): raise ValueError('Signal date must be ISO YYYY-MM-DD.')
    try: parsed=date.fromisoformat(value)
    except ValueError: raise ValueError('Signal date must be ISO YYYY-MM-DD.') from None
    if parsed.isoformat()!=value: raise ValueError('Signal date must be ISO YYYY-MM-DD.')
    return value


@contextmanager
def _connect(path):
    path=Path(path)
    if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):
        raise ValueError('Journal path must not be a link.')
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True,timeout=10,isolation_level=None)
    try:
        db.execute('PRAGMA synchronous=FULL')
        yield db
    finally: db.close()


def _validate(db):
    if db.execute('PRAGMA user_version').fetchone()[0]!=SCHEMA: raise ValueError('Unsupported journal version.')
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if tables!={'session','intents'}: raise ValueError('Invalid journal schema.')
    columns=lambda table:[row[1] for row in db.execute('PRAGMA table_info('+table+')')]
    if columns('session')!=['id','account_id','validation_sha256','baseline','limits_json','stopped'] or columns('intents')!=['client_id','symbol','signal_date','side','quantity','limit_price','position_before','state','order_id','broker_status','filled_qty','filled_avg_price','position_after']:
        raise ValueError('Invalid journal columns.')
    indexes=set()
    for row in db.execute('PRAGMA index_list(intents)'):
        if row[2]:
            name=row[1].replace("'","''")
            indexes.add(tuple(x[2] for x in db.execute("PRAGMA index_info('"+name+"')")))
    if ('client_id',) not in indexes or ('symbol','signal_date') not in indexes:
        raise ValueError('Journal uniqueness constraints are missing.')
    intents=db.execute('SELECT client_id,symbol,signal_date,side,quantity,limit_price,position_before,state,order_id,broker_status,filled_qty,filled_avg_price,position_after FROM intents LIMIT 10001').fetchall()
    if len(intents)>10000: raise ValueError('Journal exceeds the inspection limit.')
    for ident,symbol,day,side,qty,price,before,state,order_id,status,filled,avg,after in intents:
        _text(ident,'client ID',r'paper_[0-9a-f]{32}'); _text(symbol,'symbol',r'[A-Z][A-Z0-9.\-]{0,14}'); _date(day)
        if side not in ('buy','sell') or state not in STATES: raise ValueError('Invalid saved intent.')
        _positive_int(qty,'quantity');_positive_int(before,'previous position',zero=True);_positive_int(filled,'filled quantity',zero=True)
        if _decimal(price,'limit price',positive=True)!=price or filled>qty: raise ValueError('Invalid saved intent.')
        if filled:
            if _decimal(avg,'average fill price',positive=True)!=avg: raise ValueError('Invalid saved fill price.')
        elif avg is not None: raise ValueError('Invalid saved fill price.')
        if state=='unknown':
            if order_id is not None or status is not None or filled or after is not None: raise ValueError('Invalid unknown intent.')
            continue
        _text(order_id,'order ID',r'[A-Za-z0-9_-]{1,128}')
        if state in ('pending','partial'):
            if status not in PENDING or (state=='partial')!=(filled>0) or after is not None: raise ValueError('Invalid pending intent.')
        elif status not in TERMINAL: raise ValueError('Invalid terminal intent.')
        if status=='filled' and filled!=qty: raise ValueError('Invalid filled quantity.')
        if status=='partially_filled' and not 0<filled<qty: raise ValueError('Invalid partial quantity.')
        if state=='terminal_pending' and after is not None: raise ValueError('Invalid unreconciled position.')
        if state=='resolved':
            _positive_int(after,'current position',zero=True)
            if after!=(before+filled if side=='buy' else before-filled): raise ValueError('Invalid reconciled position.')
    rows=db.execute('SELECT id,account_id,validation_sha256,baseline,limits_json,stopped FROM session').fetchall()
    if len(rows)!=1 or rows[0][0]!=1 or rows[0][5] not in (0,1): raise ValueError('Invalid journal session.')
    _,account,digest,baseline,limits,stopped=rows[0]
    _account(account); _text(digest,'validation digest',r'[0-9a-f]{64}')
    if _decimal(baseline,'baseline',positive=True)!=baseline: raise ValueError('Invalid saved baseline.')
    try: parsed=json.loads(limits)
    except (ValueError,TypeError): raise ValueError('Invalid saved limits.') from None
    if _limits(parsed)!=limits: raise ValueError('Invalid saved limits.')
    return {'account_id':account,'validation_sha256':digest,'baseline':baseline,'limits':parsed,'stopped':bool(stopped)}


def create(path,*,account_id,validation_sha256,baseline,limits):
    """Create a new stopped session at a previously nonexistent path."""
    _account(account_id)
    _text(validation_sha256,'validation digest',r'[0-9a-f]{64}')
    baseline=_decimal(baseline,'baseline',positive=True); encoded=_limits(limits)
    path=Path(path)
    with path.open('xb'): pass
    with _connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('CREATE TABLE session (id INTEGER PRIMARY KEY CHECK(id=1), account_id TEXT NOT NULL, validation_sha256 TEXT NOT NULL, baseline TEXT NOT NULL, limits_json TEXT NOT NULL, stopped INTEGER NOT NULL CHECK(stopped IN (0,1)))')
            db.execute('CREATE TABLE intents (client_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, signal_date TEXT NOT NULL, side TEXT NOT NULL, quantity INTEGER NOT NULL, limit_price TEXT NOT NULL, position_before INTEGER NOT NULL, state TEXT NOT NULL, order_id TEXT, broker_status TEXT, filled_qty INTEGER NOT NULL, filled_avg_price TEXT, position_after INTEGER, UNIQUE(symbol,signal_date))')
            db.execute('INSERT INTO session VALUES(1,?,?,?,?,1)',(account_id,validation_sha256,baseline,encoded))
            db.execute('PRAGMA user_version=1')
            db.execute('COMMIT')
        except Exception:
            db.execute('ROLLBACK'); raise
    return Journal(path,account_id=account_id,validation_sha256=validation_sha256)


def read_session(path):
    """Read validated local session metadata for account-bound recovery only."""
    with _connect(path) as db:
        db.execute('BEGIN')
        try:
            result=_validate(db)
            db.execute('COMMIT')
            return result
        except Exception:
            db.execute('ROLLBACK'); raise


class Journal:
    def __init__(self,path,*,account_id,validation_sha256):
        self.path=Path(path)
        self.account_id=_account(account_id)
        self.validation_sha256=_text(validation_sha256,'validation digest',r'[0-9a-f]{64}')
        with _connect(self.path) as db: self._session(db)

    def _session(self,db):
        state=_validate(db)
        if state['account_id']!=self.account_id or state['validation_sha256']!=self.validation_sha256:
            raise ValueError('Journal account or validation does not match.')
        return state

    def inspect(self):
        with _connect(self.path) as db:
            db.execute('BEGIN')
            try:
                session=self._session(db)
                rows=db.execute('SELECT client_id,symbol,signal_date,side,quantity,limit_price,position_before,state,order_id,broker_status,filled_qty,filled_avg_price,position_after FROM intents ORDER BY rowid LIMIT 10001').fetchall()
                if len(rows)>10000: raise ValueError('Journal exceeds the inspection limit.')
                keys=('client_id','symbol','signal_date','side','quantity','limit_price','position_before','state','order_id','broker_status','filled_qty','filled_avg_price','position_after')
                items=[dict(zip(keys,row)) for row in rows]
                if any(row['state'] not in STATES for row in items): raise ValueError('Invalid intent state.')
                db.execute('COMMIT')
                return {'session':session,'intents':items,'notice':'Local journal only; broker and positions still require reconciliation.'}
            except Exception:
                db.execute('ROLLBACK'); raise

    def stop(self):
        with _connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            try: self._session(db); db.execute('UPDATE session SET stopped=1 WHERE id=1'); db.execute('COMMIT')
            except Exception: db.execute('ROLLBACK'); raise

    def start(self,*,baseline):
        baseline=_decimal(baseline,'baseline',positive=True)
        with _connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                session=self._session(db)
                if baseline!=session['baseline']: raise ValueError('Session baseline changed; start a new session.')
                if db.execute("SELECT 1 FROM intents WHERE state!='resolved' LIMIT 1").fetchone():
                    raise ValueError('An earlier intent is unresolved; reconciliation is required.')
                db.execute('UPDATE session SET stopped=0 WHERE id=1'); db.execute('COMMIT')
            except Exception: db.execute('ROLLBACK'); raise

    def claim_intent(self,*,symbol,signal_date,side,quantity,limit_price,position_before):
        _text(symbol,'symbol',r'[A-Z][A-Z0-9.\-]{0,14}'); _date(signal_date)
        if side not in ('buy','sell'): raise ValueError('Invalid order side.')
        quantity=_positive_int(quantity,'quantity'); limit_price=_decimal(limit_price,'limit price',positive=True)
        position_before=_positive_int(position_before,'previous position',zero=True)
        client_id='paper_'+uuid.uuid4().hex
        with _connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                session=self._session(db)
                if session['stopped']: raise ValueError('The paper session is stopped.')
                if db.execute("SELECT 1 FROM intents WHERE state!='resolved' LIMIT 1").fetchone():
                    raise ValueError('An earlier intent is unresolved; reconciliation is required.')
                limits=session['limits']
                if quantity>limits['max_order_shares'] or Decimal(limit_price)*quantity>Decimal(limits['max_order_notional']):
                    raise ValueError('The intended order exceeds frozen size or notional limits.')
                if side=='buy' and position_before+quantity>limits['max_position_shares']:
                    raise ValueError('The intended position exceeds its frozen limit.')
                if side=='sell' and quantity>position_before:
                    raise ValueError('A sell cannot exceed the verified long position.')
                try:
                    db.execute('INSERT INTO intents VALUES(?,?,?,?,?,?,?,?,NULL,NULL,0,NULL,NULL)',
                        (client_id,symbol,signal_date,side,quantity,limit_price,position_before,'unknown'))
                except sqlite3.IntegrityError:
                    raise ValueError('This symbol and signal date already have an intent.') from None
                db.execute('COMMIT')
            except Exception: db.execute('ROLLBACK'); raise
        return {'client_id':client_id,'state':'unknown','notice':'Persisted before submission; do not retry after an ambiguous result.'}

    def observe(self,client_id,*,order_id,status,filled_qty,filled_avg_price=None):
        _text(client_id,'client ID',r'paper_[0-9a-f]{32}')
        _text(order_id,'order ID',r'[A-Za-z0-9_-]{1,128}')
        if status not in TERMINAL|PENDING: raise ValueError('Unknown broker status; intent stays unresolved.')
        filled_qty=_positive_int(filled_qty,'filled quantity',zero=True)
        if filled_qty:
            filled_avg_price=_decimal(filled_avg_price,'average fill price',positive=True)
        elif filled_avg_price is not None: raise ValueError('An unfilled order cannot have an average fill price.')
        with _connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                self._session(db)
                row=db.execute('SELECT quantity,state,order_id,filled_qty FROM intents WHERE client_id=?',(client_id,)).fetchone()
                if row is None or row[1]=='resolved': raise ValueError('Intent is missing or already resolved.')
                quantity,_,previous_id,previous_filled=row
                if previous_id is not None and previous_id!=order_id: raise ValueError('Broker order ID changed.')
                if filled_qty>quantity or filled_qty<previous_filled: raise ValueError('Filled quantity is invalid or went backwards.')
                if status=='filled' and filled_qty!=quantity: raise ValueError('Filled status does not match quantity.')
                if status=='partially_filled' and not 0<filled_qty<quantity: raise ValueError('Partial fill quantity is inconsistent.')
                state='terminal_pending' if status in TERMINAL else ('partial' if filled_qty else 'pending')
                db.execute('UPDATE intents SET state=?,order_id=?,broker_status=?,filled_qty=?,filled_avg_price=? WHERE client_id=?',
                           (state,order_id,status,filled_qty,filled_avg_price,client_id))
                db.execute('COMMIT')
            except Exception: db.execute('ROLLBACK'); raise
        return {'client_id':client_id,'state':state,'notice':'Still unresolved until terminal fill and positions are reconciled.'}

    def reconcile_terminal(self,client_id,*,order_id,status,filled_qty,filled_avg_price,position_after,positions_confirmed,fills_confirmed,confirmed):
        """Record an explicit caller-verified terminal and position reconciliation.

        Caller must independently establish account identity, complete fills and
        current broker position; this function cannot verify those assertions.
        """
        if confirmed is not True or positions_confirmed is not True or fills_confirmed is not True:
            raise ValueError('Explicit position and fill reconciliation confirmation is required.')
        _text(client_id,'client ID',r'paper_[0-9a-f]{32}'); _text(order_id,'order ID',r'[A-Za-z0-9_-]{1,128}')
        if status not in TERMINAL: raise ValueError('Only a terminal broker status can be reconciled.')
        filled_qty=_positive_int(filled_qty,'filled quantity',zero=True)
        position_after=_positive_int(position_after,'current position',zero=True)
        if filled_qty: filled_avg_price=_decimal(filled_avg_price,'average fill price',positive=True)
        elif filled_avg_price is not None: raise ValueError('An unfilled order cannot have an average fill price.')
        with _connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                self._session(db)
                row=db.execute('SELECT side,quantity,state,order_id,broker_status,filled_qty,filled_avg_price,position_before FROM intents WHERE client_id=?',(client_id,)).fetchone()
                if row is None or row[2]!='terminal_pending': raise ValueError('A previously observed terminal outcome is required.')
                side,quantity,_,saved_id,saved_status,saved_qty,saved_avg,position_before=row
                if (order_id,status,filled_qty,filled_avg_price)!=(saved_id,saved_status,saved_qty,saved_avg):
                    raise ValueError('Reconciliation does not match the observed terminal order.')
                expected=position_before+filled_qty if side=='buy' else position_before-filled_qty
                if expected<0 or position_after!=expected: raise ValueError('Broker position does not reconcile with the fills.')
                db.execute("UPDATE intents SET state='resolved',position_after=? WHERE client_id=?",(position_after,client_id));db.execute('COMMIT')
            except Exception: db.execute('ROLLBACK'); raise
        return {'client_id':client_id,'state':'resolved','notice':'Caller supplied the reconciliation; independent broker verification is required.'}
