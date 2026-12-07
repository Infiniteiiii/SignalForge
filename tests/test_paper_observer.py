"""GET-only observer transport tests; no network or real credentials."""
import unittest
from unittest.mock import patch

import paper_broker
from tests import test_paper_broker as fixtures


class ObserverTests(unittest.TestCase):
    def client(self,opener):
        return paper_broker.PaperBroker('PKtest','fixture-secret',_opener=opener,_now=lambda:fixtures.NOW)

    def test_observer_is_separate_and_get_only(self):
        opener=fixtures.Opener(fixtures.snapshot_items()[:3]+[fixtures.order()])
        broker=self.client(opener); observer=broker.observer()
        self.assertIsNot(observer,broker)
        self.assertIs(observer.read_only,True)
        self.assertNotIn('fixture-secret',repr(observer))
        observer.begin_refresh()
        snapshot=observer.account_snapshot()
        lookup=observer.lookup('intent-1')
        observer.end_refresh()
        self.assertEqual(snapshot['status'],'ACTIVE')
        self.assertEqual(lookup['status'],'new')
        self.assertTrue(all(request.get_method()=='GET' for request in opener.requests))
        self.assertTrue(all(request.full_url.startswith(paper_broker.PAPER+'/') for request in opener.requests))
        with self.assertRaisesRegex(ValueError,'cannot submit'): observer.submit_limit('SPY','buy',1,'10','id')
        with self.assertRaisesRegex(ValueError,'cannot send'): observer._request(paper_broker.PAPER,'/v2/orders',payload={})
        self.assertEqual(len(opener.requests),4)

    def test_budget_lock_count_and_deadline(self):
        opener=fixtures.Opener([fixtures.order()]*20); observer=self.client(opener).observer()
        with self.assertRaises(ValueError): observer.account_snapshot()
        for seconds in (0,31,True):
            with self.assertRaises(ValueError): observer.begin_refresh(seconds)
        observer.begin_refresh()
        with self.assertRaisesRegex(ValueError,'already in progress'): observer.begin_refresh()
        for _ in range(16): self.assertEqual(observer.lookup('intent-1')['outcome'],'known')
        self.assertEqual(observer.lookup('intent-1')['outcome'],'unknown')
        self.assertEqual(len(opener.requests),16)
        observer.end_refresh()
        with patch.object(paper_broker.time,'monotonic',side_effect=[0,3]):
            observer.begin_refresh(seconds=1)
            with self.assertRaisesRegex(ValueError,'expired'): observer._request(paper_broker.PAPER,'/v2/account')
            observer.end_refresh()


if __name__=='__main__': unittest.main()
