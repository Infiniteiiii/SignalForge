"""Explicit paper-only order transport; no scheduler or automatic submission.

This is not an execution system: it does not enforce risk limits, reconcile
positions, handle fills, persist order IDs, or authorize trading.
"""
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

PAPER_URL = 'https://paper-api.alpaca.markets'
MAX_BYTES = 1_000_000


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _credentials(key, secret):
    for value in (key, secret):
        if not isinstance(value, str) or not value or len(value) > 512 or not all(33 <= ord(c) <= 126 for c in value):
            raise ValueError('Enter valid paper credentials without spaces or hidden characters.')
    if not key.startswith('PK'):
        raise ValueError('Use a paper API key starting with PK.')
    return {'APCA-API-KEY-ID': key, 'APCA-API-SECRET-KEY': secret, 'Accept': 'application/json'}


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        raise ValueError('Use a unique client order ID containing letters, numbers, underscores or hyphens.')
    return value


def _decode(response, client_id, expected=None):
    raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES: raise ValueError('Oversized response.')
    body = json.loads(raw)
    if (not isinstance(body, dict) or body.get('client_order_id') != client_id or
        not isinstance(body.get('id'), str) or not body['id'] or
        not isinstance(body.get('status'), str) or not body['status']):
        raise ValueError('Invalid order response.')
    if expected is not None:
        try:
            qty = Decimal(body['qty']) if isinstance(body.get('qty'), str) else None
            if (body.get('symbol') != expected['symbol'] or body.get('side') != expected['side'] or
                body.get('type') != expected['type'] or body.get('time_in_force') != expected['time_in_force'] or
                qty is None or not qty.is_finite() or qty != Decimal(expected['qty'])):
                raise ValueError('Order response does not match the request.')
        except (InvalidOperation, KeyError):
            raise ValueError('Invalid order quantity.') from None
    return {'outcome':'known', 'client_order_id':client_id, 'order_id':body['id'],
            'status':body['status'], 'note':'Broker status is not proof of a fill; reconcile positions and fills separately.'}


def submit(key, secret, *, symbol, side, quantity, client_order_id, _opener=None):
    """Attempt one explicit paper market order; uncertainty is NEVER retried.

    Caller must persist a unique client_order_id before calling. A returned
    unknown means the order may have been accepted; reconcile before any new
    submission. This function does not implement or approve automated trading.
    """
    headers = _credentials(key, secret)
    client_id = _id(client_order_id)
    if not isinstance(symbol, str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,23}', symbol):
        raise ValueError('Enter a valid uppercase stock symbol.')
    if side not in ('buy', 'sell') or type(quantity) is not int or not 1 <= quantity <= 1_000_000:
        raise ValueError('Enter a valid side and positive whole-share quantity.')
    payload = {'symbol':symbol, 'side':side, 'qty':str(quantity), 'type':'market',
               'time_in_force':'day', 'client_order_id':client_id}
    headers['Content-Type'] = 'application/json'
    request = Request(PAPER_URL+'/v2/orders', data=json.dumps(payload).encode('utf-8'), headers=headers, method='POST')
    opener = _opener if _opener is not None else build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=15) as response:
            if response.status not in (200, 201): raise ValueError('Unexpected status.')
            return _decode(response, client_id, payload)
    except Exception:
        return {'outcome':'unknown','client_order_id':client_id,
                'note':'The paper order may have been accepted. Do not resubmit; reconcile by client order ID.'}


def lookup(key, secret, *, client_order_id, _opener=None):
    """Look up a paper order; a missing or failed response remains unresolved."""
    headers = _credentials(key, secret)
    client_id = _id(client_order_id)
    request = Request(PAPER_URL+'/v2/orders:by_client_order_id?'+urlencode({'client_order_id':client_id}), headers=headers, method='GET')
    opener = _opener if _opener is not None else build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=15) as response:
            if response.status != 200: raise ValueError('Unexpected status.')
            return _decode(response, client_id)
    except Exception:
        return {'outcome':'unknown','client_order_id':client_id,
                'note':'The lookup did not establish the order outcome. Do not automatically resubmit.'}
