"""Offline paper pilot integration tests: fake broker only, no real orders."""
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

import backtest
import paper_market_data
import paper_pilot
import validation


RULES={'features':[{'id':'price','kind':'close','window':None}],
       'entry':{'combine':'all','conditions':[{'left':'price','operator':'above','right':{'value':'10'}}]},
       'exit':{'combine':'all','conditions':[{'left':'price','operator':'below','right':{'value':'10'}}]}}


class FakeBroker:
    def __init__(self):
        self.account_id=str(uuid.uuid4()); self.calls=[]; self.position=0; self.open_orders=0
        self.equity='10000'; self.cash='10000'; self.buying_power='10000'; self.is_open=True
        self.status='ACTIVE'; self.blocked=False; self.currency='USD'; self.outcome='known'
        self.saved_order=None; self.on_submit=None; self.signal_close='11'
        self.lookup_calls=[];self.account_snapshot_calls=0

    def snapshot(self,symbol):
        now=datetime.now(timezone.utc).isoformat()
        return {'account_id':self.account_id,'status':self.status,'blocked':self.blocked,'currency':self.currency,
                'equity':self.equity,'cash':self.cash,'buying_power':self.buying_power,
                'open_order_count':self.open_orders,'positions':[] if not self.position else [{'symbol':symbol,'quantity':str(self.position)}],
                'is_open':self.is_open,'clock_timestamp':now,'quote':{'timestamp':now,'bid':'9.99','ask':'10.01'}}

    def completed_bars(self,symbol,start_date):
        bars=[{'date':'2026-03-02','open':'10','high':'10','low':'10','close':'10','volume':100},
              {'date':'2026-03-03','open':self.signal_close,'high':self.signal_close,'low':self.signal_close,'close':self.signal_close,'volume':100}]
        return {'symbol':symbol,'feed':'iex','bars':bars,'bars_sha256':paper_market_data.bars_digest(bars),
                'last_completed_session':'2026-03-03'}

    def submit_limit(self,symbol,side,quantity,limit_price,client_id):
        self.calls.append(client_id)
        if self.on_submit: self.on_submit(client_id)
        if self.outcome=='timeout': raise TimeoutError('simulated timeout')
        self.saved_order={'outcome':'known','client_order_id':client_id,'order_id':'order-1','symbol':symbol,
                          'side':side,'quantity':str(quantity),'limit_price':str(limit_price),'status':'new',
                          'filled_quantity':'0','filled_avg_price':None}
        return dict(self.saved_order)

    def lookup(self,client_id):
        self.lookup_calls.append(client_id)
        return dict(self.saved_order) if self.saved_order else {'outcome':'unknown'}

    def account_snapshot(self):
        self.account_snapshot_calls+=1
        return self.snapshot('EXAMPLE')


class PaperPilotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root=Path(self.temp.name)
        self.patch=patch.object(paper_pilot,'_STATE_ROOT',self.root/'state');self.patch.start();self.addCleanup(self.patch.stop)
        paper=self.root/'paper.pdf';paper.write_bytes(b'invented source')
        original=self.root/'original.csv'; later=self.root/'later.csv'
        self.write_csv(original,'2026-01',[(10,11),(12,9),(11,12),(12,9)])
        self.write_csv(later,'2026-02',[(10,11),(10,12),(12,9),(13,11),(10,12),(12,9),(13,11),(10,12),(12,9),(13,9)])
        simulation=backtest.run_backtest(original,RULES,starting_cash='1000',fee_bps=0,slippage_bps=0)
        sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        run=self.root/'run.json';self.run=run
        record={'format_version':1,'kind':'historical_research_simulation',
                'paper':{'path':str(paper),'sha256':sha(paper)},'csv':{'path':str(original),'sha256':sha(original)},
                'human_review_notes':'Synthetic review notes for testing the validation workflow.',
                'assumptions':{'starting_cash_usd':'1000','fee_bps':0,'slippage_bps':0},'simulation':simulation}
        run.write_text(json.dumps(record),encoding='utf-8')
        plan=validation.create_plan(run,symbol='EXAMPLE',min_bars=2,min_roundtrips=1,max_drawdown='100')
        report=validation.evaluate_plan(plan,later,same_instrument_source=True,prior_exposure='unknown')
        self.assertTrue(report['conditions_met'])
        self.report=self.root/'validation.json';self.report.write_text(json.dumps(report),encoding='utf-8')
        self.paper=paper;self.original=original;self.later=later
        self.broker=FakeBroker()
        self.limits={'max_position_shares':10,'max_order_shares':5,'max_order_notional':'1000','max_session_loss':'100'}
        self.session=paper_pilot.connect(self.report,self.broker,self.limits)

    @staticmethod
    def write_csv(path,month,prices):
        with path.open('w',newline='',encoding='utf-8') as stream:
            writer=csv.writer(stream);writer.writerow(['date','open','high','low','close','volume'])
            for day,(open_,close) in enumerate(prices,1):writer.writerow([f'{month}-{day:02}',open_,max(open_,close),min(open_,close),close,100])

    def ready(self):
        paper_pilot.start(self.session,self.broker)
        return paper_pilot.prepare(self.session,self.broker,quantity=2,limit_price='10.00')

    def test_stopped_start_stop_and_binding(self):
        self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])
        with self.assertRaises(ValueError): paper_pilot.prepare(self.session,self.broker,quantity=2,limit_price='10.00')
        self.ready();self.assertFalse(paper_pilot.status(self.session)['session']['stopped'])
        paper_pilot.stop(self.session);self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])
        other=FakeBroker(); other.account_id=self.broker.account_id
        self.assertEqual(paper_pilot.connect(self.report,other,self.limits)['account_id'],self.session['account_id'])
        with self.assertRaises(ValueError):paper_pilot.connect(self.report,other,{**self.limits,'max_order_shares':4})

    def test_stopped_connect_needs_account_but_start_still_needs_fresh_market(self):
        class StaleMarketBroker(FakeBroker):
            def snapshot(self, symbol):
                raise ValueError('Market clock or quote is stale.')
            def account_snapshot(self):
                return {'account_id': self.account_id, 'status': 'ACTIVE', 'blocked': False,
                        'currency': 'USD', 'equity': self.equity, 'cash': self.cash,
                        'positions': [], 'open_order_count': 0}

        broker = StaleMarketBroker()
        broker.account_id = self.broker.account_id
        session = paper_pilot.connect(self.report, broker, self.limits)
        self.assertTrue(paper_pilot.status(session)['session']['stopped'])
        with self.assertRaisesRegex(ValueError, 'stale'):
            paper_pilot.start(session, broker)
        self.assertTrue(paper_pilot.status(session)['session']['stopped'])

    def test_final_freshness_allows_only_small_future_clock_skew(self):
        now = datetime.now(timezone.utc)
        paper_pilot._fresh((now + timedelta(seconds=1)).isoformat())
        with self.assertRaisesRegex(ValueError, 'stale'):
            paper_pilot._fresh((now + timedelta(seconds=3)).isoformat())

    def test_one_post_after_unknown_persisted_and_confirmation(self):
        proposed=self.ready()
        def check(ident):
            intents=paper_pilot.status(self.session)['intents']
            self.assertEqual((intents[0]['client_id'],intents[0]['state']),(ident,'unknown'))
        self.broker.on_submit=check
        with self.assertRaises(ValueError):paper_pilot.dispatch(proposed,self.broker,confirmed=False)
        self.assertFalse(self.broker.calls)
        result=paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.assertEqual(result['outcome'],'known');self.assertEqual(len(self.broker.calls),1)
        self.assertEqual(result['journal']['intents'][0]['state'],'pending')
        with self.assertRaises(ValueError):paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.assertEqual(len(self.broker.calls),1)

    def test_unknown_timeout_blocks_restart_and_no_retry(self):
        proposed=self.ready();self.broker.outcome='timeout'
        result=paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.assertEqual(result['outcome'],'unknown');self.assertEqual(len(self.broker.calls),1)
        paper_pilot.stop(self.session)
        with self.assertRaises(ValueError):paper_pilot.start(self.session,self.broker)
        self.assertEqual(paper_pilot.reconcile(self.session,self.broker)['intents'][0]['state'],'unknown')
        self.assertEqual(len(self.broker.calls),1)

    def test_partial_then_terminal_reconcile_and_duplicate_signal(self):
        proposed=self.ready();paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.broker.saved_order.update(status='partially_filled',filled_quantity='1',filled_avg_price='10.00')
        self.assertEqual(paper_pilot.reconcile(self.session,self.broker)['intents'][0]['state'],'partial')
        self.broker.saved_order.update(status='filled',filled_quantity='2',filled_avg_price='10.00');self.broker.position=1
        with self.assertRaises(ValueError):paper_pilot.reconcile(self.session,self.broker)
        self.broker.position=2
        self.assertEqual(paper_pilot.reconcile(self.session,self.broker)['intents'][0]['state'],'resolved')
        with self.assertRaises(ValueError):paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.assertEqual(len(self.broker.calls),1)

    def test_blocked_account_market_orders_loss_cash_and_position(self):
        for attr,value in [('status','INACTIVE'),('blocked',True),('currency','CAD'),('open_orders',1),('is_open',False),('equity','9900'),('position',1)]:
            before=getattr(self.broker,attr);setattr(self.broker,attr,value)
            with self.subTest(attr=attr),self.assertRaises(ValueError):paper_pilot.start(self.session,self.broker)
            setattr(self.broker,attr,before)
        paper_pilot.start(self.session,self.broker);self.broker.cash='1';self.broker.buying_power='1'
        with self.assertRaises(ValueError):paper_pilot.prepare(self.session,self.broker,quantity=2,limit_price='10.00')
        self.assertFalse(self.broker.calls)

    def test_changed_validation_sources_and_expired_proposal_block(self):
        proposed=self.ready()
        expired={**proposed,'prepared_at_utc':(datetime.now(timezone.utc)-timedelta(minutes=2)).isoformat()}
        with self.assertRaises(ValueError):paper_pilot.dispatch(expired,self.broker,confirmed=True)
        for path in (self.paper,self.original,self.later,self.report):
            original=path.read_bytes();path.write_bytes(original+b'changed')
            try:
                with self.subTest(path=path.name),self.assertRaises(ValueError):paper_pilot.dispatch(proposed,self.broker,confirmed=True)
            finally:path.write_bytes(original)
        self.assertFalse(self.broker.calls)

    def test_mismatch_symbol_and_fill_price_remain_unresolved(self):
        proposed=self.ready();paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.broker.saved_order.update(symbol='WRONG')
        with self.assertRaises(ValueError):paper_pilot.reconcile(self.session,self.broker)
        self.broker.saved_order.update(symbol='EXAMPLE',status='filled',filled_quantity='2',filled_avg_price='10.01')
        with self.assertRaises(ValueError):paper_pilot.reconcile(self.session,self.broker)
        self.assertNotEqual(paper_pilot.status(self.session)['intents'][0]['state'],'resolved')

    def test_concurrent_dispatch_only_one_post(self):
        proposed=self.ready(); gate=threading.Barrier(2);out=[]
        def run():
            gate.wait()
            try:out.append(('result',paper_pilot.dispatch(proposed,self.broker,confirmed=True)))
            except ValueError:out.append(('blocked',None))
        threads=[threading.Thread(target=run) for _ in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(len(self.broker.calls),1)
        self.assertEqual(len(paper_pilot.status(self.session)['intents']),1)

    def test_account_canonical_journal_rejects_different_validation(self):
        plan=validation.create_plan(self.run,symbol='EXAMPLE',min_bars=3,min_roundtrips=1,max_drawdown='100')
        other=validation.evaluate_plan(plan,self.later,same_instrument_source=True,prior_exposure='unknown')
        self.assertTrue(other['conditions_met'])
        other_path=self.root/'other-validation.json';other_path.write_text(json.dumps(other),encoding='utf-8')
        original=paper_pilot._journal_path(self.session['account_id']).read_bytes()
        with self.assertRaises(ValueError): paper_pilot.connect(other_path,self.broker,self.limits)
        self.assertEqual(paper_pilot._journal_path(self.session['account_id']).read_bytes(),original)

    def test_stop_after_prepare_blocks_dispatch(self):
        proposed=self.ready();paper_pilot.stop(self.session)
        with self.assertRaises(ValueError):paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.assertFalse(self.broker.calls)

    def test_freshness_failure_after_claim_blocks_post_and_stays_unresolved(self):
        proposed=self.ready()
        with patch('paper_pilot._fresh',side_effect=[None,None,ValueError('stale')]):
            result=paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        self.assertEqual(result['outcome'],'not_submitted')
        self.assertFalse(self.broker.calls)
        state=paper_pilot.status(self.session)
        self.assertTrue(state['session']['stopped'])
        self.assertEqual(state['intents'][0]['state'],'unknown')
        with self.assertRaises(ValueError):paper_pilot.start(self.session,self.broker)

    def test_two_processes_cannot_claim_the_same_account_signal(self):
        self.ready()
        script=('import sys;from paper_journal import Journal;'
                'j=Journal(sys.argv[1],account_id=sys.argv[2],validation_sha256=sys.argv[3]);'
                '\ntry:\n j.claim_intent(symbol="EXAMPLE",signal_date="2026-03-03",side="buy",quantity=2,limit_price="10.00",position_before=0);print("claimed")'
                '\nexcept ValueError:\n print("blocked")')
        args=[sys.executable,'-B','-c',script,str(paper_pilot._journal_path(self.session['account_id'])),
              self.session['account_id'],self.session['validation_sha256']]
        workers=[subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                                  cwd=str(Path(paper_pilot.__file__).resolve().parent),
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) for _ in range(2)]
        outcomes=[]
        for process in workers:
            output,error=process.communicate(timeout=20)
            self.assertEqual(process.returncode,0,error)
            outcomes.append(output.strip())
        self.assertEqual(sorted(outcomes),['blocked','claimed'])
        self.assertEqual(paper_pilot.status(self.session)['intents'][0]['state'],'unknown')
        self.assertFalse(self.broker.calls)

    def test_recover_stops_and_reconciles_without_research_sources(self):
        proposed=self.ready(); result=paper_pilot.dispatch(proposed,self.broker,confirmed=True)
        ident=result['client_order_id']
        self.broker.saved_order.update(status='filled',filled_quantity='2',filled_avg_price='10.00')
        self.broker.position=2
        for path in (self.report,self.run,self.paper,self.original,self.later):path.unlink()
        account_reads_before_recovery = self.broker.account_snapshot_calls
        recovered=paper_pilot.recover(self.broker)
        self.assertTrue(recovered['session']['stopped'])
        self.assertEqual((recovered['intents'][0]['state'],recovered['intents'][0]['position_after']),('resolved',2))
        self.assertEqual(self.broker.lookup_calls,[ident])
        self.assertEqual(self.broker.account_snapshot_calls-account_reads_before_recovery,2)
        self.assertEqual(self.broker.calls,[ident])  # No new submission during recovery.


if __name__=='__main__':unittest.main()
