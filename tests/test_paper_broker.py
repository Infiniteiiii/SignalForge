import json
from datetime import datetime, timezone, timedelta
import unittest
from unittest.mock import patch

import paper_broker as module
NOW=datetime(2026,1,5,16,0,tzinfo=timezone.utc)


class Response:
    def __init__(self,body,status=200): self.body=body; self.status=status
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self,n): return json.dumps(self.body).encode()


class Opener:
    def __init__(self,items): self.items=list(items); self.requests=[]
    def open(self,request,timeout):
        self.requests.append(request)
        item=self.items.pop(0)
        if isinstance(item,Exception): raise item
        return Response(item)


def snapshot_items():
    timestamp=NOW.isoformat()
    return [
        {'id':'d2a3e315-402e-452d-9e6a-5f2ab1d48793','status':'ACTIVE','currency':'USD','trading_blocked':False,
         'account_blocked':False,'trade_suspended_by_user':False,
         'equity':'1000.00','cash':'800.00','buying_power':'800.00'},
        [{'symbol':'SPY','qty':'1','side':'long'}],[],{'is_open':True,'timestamp':timestamp},
        {'symbol':'SPY','status':'active','class':'us_equity','tradable':True},
        {'symbol':'SPY','quote':{'bp':'99.01','ap':'99.03','t':timestamp}},
    ]


def order():
    return {'id':'order-1','client_order_id':'intent-1','symbol':'SPY','side':'buy','qty':'2',
            'type':'limit','time_in_force':'day','extended_hours':False,'limit_price':'100.00',
            'filled_qty':'0','filled_avg_price':None,'status':'new'}


class BrokerTests(unittest.TestCase):
    def client(self,opener): return module.PaperBroker('PKtest','secret',_opener=opener,_now=lambda:NOW)

    def test_snapshot_checks_fixed_endpoints_and_separate_requests(self):
        opener=Opener(snapshot_items()); result=self.client(opener).snapshot('SPY')
        self.assertEqual(result['positions'],[{'symbol':'SPY','quantity':'1'}])
        self.assertEqual(result['open_order_count'],0)
        self.assertEqual(result['quote']['ask'],'99.03')
        self.assertEqual(len(opener.requests),6)
        self.assertTrue(all(x.full_url.startswith((module.PAPER+'/',module.DATA+'/')) for x in opener.requests))
        self.assertTrue(opener.requests[-1].full_url.endswith('/v2/stocks/SPY/quotes/latest?feed=iex'))
        self.assertNotIn('secret',repr(result))

    def test_account_reconciliation_does_not_require_quote_or_unblocked_account(self):
        rows=snapshot_items()[:3]
        rows[0]['account_blocked']=True
        rows[0]['status']='DISABLED'
        opener=Opener(rows)
        result=self.client(opener).account_snapshot()
        self.assertTrue(result['blocked'])
        self.assertTrue(result['account_blocked'])
        self.assertEqual(result['status'],'DISABLED')
        self.assertEqual(len(opener.requests),3)
        self.assertTrue(all(req.full_url.startswith(module.PAPER+'/') for req in opener.requests))

    def test_slow_account_and_full_snapshot_are_rejected(self):
        with patch.object(module.time,'monotonic',side_effect=[0,11]):
            with self.assertRaisesRegex(ValueError,'took too long'):
                self.client(Opener(snapshot_items()[:3])).account_snapshot()
        with patch.object(module.time,'monotonic',side_effect=[0,1,2,11]):
            with self.assertRaisesRegex(ValueError,'took too long'):
                self.client(Opener(snapshot_items())).snapshot('SPY')

    def test_blocked_and_malformed_account_positions_and_asset_fail_closed(self):
        for index,key,value in [(0,'account_blocked',True),(0,'trade_suspended_by_user',None),
                                (0,'currency','CAD'),(4,'tradable',False),(4,'class','crypto')]:
            rows=snapshot_items(); rows[index][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError): self.client(Opener(rows)).snapshot('SPY')
        for qty in ('-1','1.5'):
            rows=snapshot_items(); rows[1][0]['qty']=qty
            with self.subTest(qty=qty),self.assertRaises(ValueError): self.client(Opener(rows)).snapshot('SPY')

    def test_stale_crossed_or_bad_quote_rejected(self):
        for key,value in [('t',(NOW-timedelta(seconds=11)).isoformat()),('bp','99.04'),('ap','0.009')]:
            rows=snapshot_items(); rows[-1]['quote'][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError): self.client(Opener(rows)).snapshot('SPY')

    def test_stale_error_identifies_clock_or_iex_quote_without_credentials(self):
        for index, timestamp_field, source in [(3, 'timestamp', 'Market clock'), (-1, 't', 'IEX quote')]:
            rows=snapshot_items()
            target=rows[index] if index==3 else rows[index]['quote']
            target[timestamp_field]=(NOW-timedelta(seconds=11)).isoformat()
            with self.subTest(source=source),self.assertRaisesRegex(ValueError, source) as caught:
                self.client(Opener(rows)).snapshot('SPY')
            self.assertNotIn('PKtest', str(caught.exception))
            self.assertNotIn('secret', str(caught.exception))

    def test_small_future_clock_skew_is_allowed_but_larger_skew_is_rejected(self):
        for index, field, source in [(3, 'timestamp', 'Market clock'), (-1, 't', 'IEX quote')]:
            for seconds in (1, 2, 3):
                rows=snapshot_items()
                target=rows[index] if index==3 else rows[index]['quote']
                target[field]=(NOW+timedelta(seconds=seconds)).isoformat()
                with self.subTest(source=source, seconds=seconds):
                    if seconds<=2:
                        self.assertEqual(self.client(Opener(rows)).snapshot('SPY')['status'], 'ACTIVE')
                    else:
                        with self.assertRaisesRegex(ValueError, f'{source} is 3.0 seconds ahead'):
                            self.client(Opener(rows)).snapshot('SPY')

        rows=snapshot_items()
        rows[-1]['quote']['t']=(NOW-timedelta(seconds=10)).isoformat()
        self.assertEqual(self.client(Opener(rows)).snapshot('SPY')['status'], 'ACTIVE')

    def test_limit_order_is_one_paper_post(self):
        opener=Opener([order()]); result=self.client(opener).submit_limit('SPY','buy',2,'100.00','intent-1')
        self.assertEqual(result['outcome'],'known')
        self.assertEqual(len(opener.requests),1)
        request=opener.requests[0]
        self.assertEqual(request.full_url,module.PAPER+'/v2/orders')
        self.assertEqual(request.get_method(),'POST')
        payload=json.loads(request.data)
        self.assertEqual((payload['type'],payload['time_in_force'],payload['extended_hours']),('limit','day',False))

    def test_uncertain_or_mismatched_submission_never_retries(self):
        for first in (OSError('secret'),{**order(),'qty':'3'},{**order(),'status':'invented'},
                      {**order(),'status':'filled'}, {**order(),'status':'partially_filled'}):
            opener=Opener([first]); result=self.client(opener).submit_limit('SPY','buy',2,'100.00','intent-1')
            self.assertEqual(result['outcome'],'unknown')
            self.assertNotIn('secret',repr(result))
            self.assertEqual(len(opener.requests),1)

    def test_lookup_invalid_or_absent_is_unknown(self):
        for response in (OSError('failure'),{**order(),'client_order_id':'other'}):
            opener=Opener([response]); self.assertEqual(self.client(opener).lookup('intent-1')['outcome'],'unknown')
        self.assertEqual(self.client(Opener([order()])).lookup('intent-1')['status'],'new')

    def test_injected_completed_bars_client_is_separate(self):
        import sys
        from types import SimpleNamespace
        calls=[]
        def collect(*args,**kwargs): calls.append((args,kwargs)); return ['bars']
        with patch.dict(sys.modules,{'paper_market_data':SimpleNamespace(collect=collect)}):
            self.assertEqual(self.client(Opener([])).completed_bars('SPY','2025-01-01'),['bars'])
        self.assertEqual(calls[0][1]['symbol'],'SPY')
        self.assertEqual(calls[0][1]['_now'],NOW)


if __name__=='__main__': unittest.main()
