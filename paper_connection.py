"""Read-only Alpaca paper-account connection; no live endpoint or orders."""
from decimal import Decimal, InvalidOperation
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


PAPER_URL = 'https://paper-api.alpaca.markets'
MAX_BYTES = 2_000_000
NOTICE = ('Read-only paper-account snapshot. Balances, positions and orders are '
          'separate requests and may change while being read. No order was sent.')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _credential(value, label):
    if not isinstance(value, str) or not value or len(value) > 512 or not all(33 <= ord(c) <= 126 for c in value):
        raise ValueError(label + ' must be entered without spaces or hidden characters.')
    return value


def _number(value, label, *, nonnegative=False):
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError('The paper account returned an invalid ' + label + '.')
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError('The paper account returned an invalid ' + label + '.') from None
    if not number.is_finite() or (nonnegative and number < 0):
        raise ValueError('The paper account returned an invalid ' + label + '.')
    return str(number)


def check_account(key, secret, *, _opener=None):
    """Fetch read-only account, position and open-order summaries.

    Credentials are explicit arguments, are never persisted or returned, and
    cannot set an endpoint, environment variable or Codex configuration. The
    optional opener exists to exercise the client with offline fakes.
    """
    key = _credential(key, 'Paper API key')
    secret = _credential(secret, 'Paper secret')
    if not key.startswith('PK'):
        raise ValueError('Use an Alpaca paper API key starting with PK.')
    opener = _opener if _opener is not None else build_opener(ProxyHandler({}), _NoRedirect())
    headers = {'APCA-API-KEY-ID': key, 'APCA-API-SECRET-KEY': secret, 'Accept': 'application/json'}

    def get(path):
        request = Request(PAPER_URL + path, headers=headers, method='GET')
        try:
            with opener.open(request, timeout=15) as response:
                if response.status != 200:
                    raise ValueError('Paper account request failed.')
                raw = response.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ValueError('Paper account response is too large.')
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise ValueError('Paper account rejected the credentials.') from None
            raise ValueError('Paper account request failed (HTTP ' + str(exc.code) + ').') from None
        except (URLError, OSError, TimeoutError):
            raise ValueError('Could not reach the Alpaca paper account.') from None
        try:
            return json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise ValueError('Paper account returned invalid data.') from None

    account = get('/v2/account')
    positions = get('/v2/positions')
    orders = get('/v2/orders?status=open&limit=500&direction=asc')
    if not isinstance(account, dict) or not isinstance(positions, list) or not isinstance(orders, list):
        raise ValueError('Paper account response is incomplete.')
    if len(positions) > 1000 or len(orders) >= 500:
        raise ValueError('Too many positions or orders to display a complete snapshot.')
    try:
        status = account['status']
        blocked = account['trading_blocked']
        if not isinstance(status, str) or not re.fullmatch(r'[A-Z_]{1,100}', status) or type(blocked) is not bool:
            raise ValueError('Paper account status is invalid.')
        snapshot = {'status': status, 'trading_blocked': blocked,
                    'equity': _number(account['equity'], 'equity'),
                    'cash': _number(account['cash'], 'cash'),
                    'buying_power': _number(account['buying_power'], 'buying power'),
                    'positions': [], 'open_order_count': len(orders), 'notice': NOTICE}
        symbols = set()
        for row in positions:
            symbol = row['symbol']
            if not isinstance(symbol, str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,23}', symbol) or symbol in symbols:
                raise ValueError('Paper account returned an invalid position.')
            symbols.add(symbol)
            snapshot['positions'].append({'symbol': symbol,
                'quantity': _number(row['qty'], 'quantity'),
                'market_value': _number(row['market_value'], 'market value')})
        return snapshot
    except (KeyError, TypeError):
        raise ValueError('Paper account response is incomplete.') from None
