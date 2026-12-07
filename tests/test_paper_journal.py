import sqlite3
from contextlib import closing
import tempfile
import threading
from pathlib import Path
import unittest
import uuid

from paper_journal import create, Journal


class PaperJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'journal.db'
        self.account=str(uuid.uuid4());self.digest='a'*64
        self.limits={'max_position_shares':20,'max_order_shares':10,'max_order_notional':'1000.00','max_session_loss':'100.00'}
        self.journal=create(self.path,account_id=self.account,validation_sha256=self.digest,baseline='10000.00',limits=self.limits)

    def start(self): self.journal.start(baseline='10000.00')
    def claim(self,**changes):
        args={'symbol':'SPY','signal_date':'2025-01-06','side':'buy','quantity':5,'limit_price':'100.00','position_before':0}
        return self.journal.claim_intent(**{**args,**changes})['client_id']
    def observe(self,ident,status,qty,avg=None):
        return self.journal.observe(ident,order_id='broker-1',status=status,filled_qty=qty,filled_avg_price=avg)
    def reconcile(self,ident,status,qty,avg,after,**changes):
        args={'order_id':'broker-1','status':status,'filled_qty':qty,'filled_avg_price':avg,'position_after':after,
              'positions_confirmed':True,'fills_confirmed':True,'confirmed':True}
        return self.journal.reconcile_terminal(ident,**{**args,**changes})

    def test_exclusive_creation_and_account_binding(self):
        self.assertTrue(self.journal.inspect()['session']['stopped'])
        with self.assertRaises(FileExistsError): create(self.path,account_id=self.account,validation_sha256=self.digest,baseline='1',limits=self.limits)
        with self.assertRaises(ValueError): Journal(self.path,account_id=str(uuid.uuid4()),validation_sha256=self.digest)
        with self.assertRaises(ValueError): Journal(self.path,account_id=self.account,validation_sha256='b'*64)
        with self.assertRaises(ValueError): Journal(self.path,account_id='PKFAKEKEY',validation_sha256=self.digest)

    def test_stopped_and_baseline_cannot_reset(self):
        with self.assertRaisesRegex(ValueError,'stopped'): self.claim()
        with self.assertRaisesRegex(ValueError,'baseline'): self.journal.start(baseline='9999.00')
        self.start();self.journal.stop()
        with self.assertRaisesRegex(ValueError,'stopped'): self.claim()

    def test_unknown_is_committed_before_dispatch_and_blocks_after_restart(self):
        self.start(); ident=self.claim()
        reopened=Journal(self.path,account_id=self.account,validation_sha256=self.digest)
        self.assertEqual(reopened.inspect()['intents'][0]['state'],'unknown')
        with self.assertRaisesRegex(ValueError,'unresolved'): reopened.claim_intent(symbol='QQQ',signal_date='2025-01-07',side='buy',quantity=1,limit_price='1',position_before=0)
        reopened.stop()
        with self.assertRaisesRegex(ValueError,'unresolved'): reopened.start(baseline='10000.00')
        self.assertEqual(len(reopened.inspect()['intents']),1)

    def test_partial_and_unknown_status_remain_blocking(self):
        self.start();ident=self.claim()
        self.assertEqual(self.observe(ident,'partially_filled',2,'100')['state'],'partial')
        with self.assertRaises(ValueError): self.observe(ident,'new-broker-status',2,'100')
        with self.assertRaises(ValueError): self.reconcile(ident,'filled',5,'100',5)
        with self.assertRaises(ValueError): self.observe(ident,'filled',1,'100')
        self.assertEqual(self.journal.inspect()['intents'][0]['state'],'partial')

    def test_terminal_needs_matched_order_fill_positions_and_confirmation(self):
        self.start();ident=self.claim();self.observe(ident,'filled',5,'100')
        with self.assertRaises(ValueError): self.reconcile(ident,'filled',5,'100',4)
        with self.assertRaises(ValueError): self.reconcile(ident,'filled',5,'100',5,confirmed=False)
        with self.assertRaises(ValueError): self.reconcile(ident,'filled',5,'100',5,fills_confirmed=False)
        with self.assertRaises(ValueError): self.reconcile(ident,'canceled',5,'100',5)
        self.assertEqual(self.reconcile(ident,'filled',5,'100',5)['state'],'resolved')
        item=self.journal.inspect()['intents'][0];self.assertEqual(item['position_after'],5)
        with self.assertRaisesRegex(ValueError,'already have'): self.claim()

    def test_cancelled_partial_uses_stored_position(self):
        self.start();ident=self.claim(side='sell',quantity=5,position_before=8)
        self.observe(ident,'canceled',2,'101')
        with self.assertRaises(ValueError): self.reconcile(ident,'canceled',2,'101',7)
        self.assertEqual(self.reconcile(ident,'canceled',2,'101',6)['state'],'resolved')

    def test_limits_are_frozen_and_claim_rechecks_size_notional_and_position(self):
        self.start()
        for kwargs in ({'quantity':11},{'quantity':10,'limit_price':'101'},{'side':'sell','quantity':1,'position_before':0},{'position_before':18}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):self.claim(**kwargs)
        self.assertEqual(self.journal.inspect()['session']['limits'],self.limits)

    def test_concurrent_claims_create_exactly_one_unknown(self):
        self.start(); gate=threading.Barrier(2); results=[]
        def attempt():
            gate.wait()
            try: results.append(('ok',self.claim()))
            except ValueError: results.append(('blocked',None))
        workers=[threading.Thread(target=attempt) for _ in range(2)]
        for worker in workers:worker.start()
        for worker in workers:worker.join()
        self.assertEqual(sorted(x[0] for x in results),['blocked','ok'])
        self.assertEqual(len(self.journal.inspect()['intents']),1)

    def test_schema_version_and_unique_constraints_checked(self):
        with closing(sqlite3.connect(self.path)) as db:db.execute('PRAGMA user_version=99')
        with self.assertRaises(ValueError): self.journal.inspect()


if __name__=='__main__':unittest.main()
