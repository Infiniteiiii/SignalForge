"""Offline monitoring integration; synthetic journal and GET-only fake."""
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch

import paper_monitor
import paper_pilot
from tests import test_paper_pilot as fixture_module


class Observer:
    read_only=True
    def __init__(self,broker): self.broker=broker; self.active=False; self.requests=[]; self.fail=False
    def begin_refresh(self):
        if self.active: raise ValueError('already active')
        self.active=True; self.requests=[]
    def end_refresh(self): self.active=False
    def account_snapshot(self):
        if not self.active: raise ValueError('not active')
        self.requests.append('account')
        if self.fail: raise RuntimeError('SENSITIVE_CREDENTIAL_VALUE')
        return self.broker.account_snapshot()
    def lookup(self,client_id):
        if not self.active: raise ValueError('not active')
        self.requests.append('lookup')
        return self.broker.lookup(client_id)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture_module.PaperPilotTests(methodName='runTest')
        self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.broker=self.fixture.broker
        self.observer=Observer(self.broker)
        self.session=paper_monitor.connect(self.observer)

    def test_empty_then_fresh_read_is_get_only_and_persisted(self):
        blank=paper_monitor.build_report(self.session)
        self.assertEqual(blank['metrics']['observations'],0)
        self.assertIsNone(blank['metrics']['account_as_of'])
        self.assertIsNone(blank['metrics']['sampled_drawdown_percent'])
        report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(self.observer.requests,['account','account'])
        self.assertFalse(self.broker.calls)
        self.assertEqual(report['metrics']['account_equity_change'],'0')
        self.assertEqual(report['metrics']['observations'],1)
        again=paper_monitor.build_report(paper_monitor.connect(self.observer))
        self.assertEqual(again['observations'],report['observations'])
        path=paper_pilot._journal_path(self.session['account_id'])
        self.assertNotEqual(path,path.with_suffix('.monitor.sqlite'))
        self.assertTrue(path.with_suffix('.monitor.sqlite').exists())

    def test_pending_partial_and_terminal_are_cumulative_and_no_new_orders(self):
        proposal=self.fixture.ready()
        paper_pilot.dispatch(proposal,self.broker,confirmed=True)
        self.assertEqual(len(self.broker.calls),1)
        self.broker.open_orders=1
        report=paper_monitor.refresh(self.session,self.observer)
        self.assertIn('unresolved_intent',report['latest_observation']['payload']['issues'])
        self.assertEqual(report['latest_observation']['payload']['journal']['state_counts'],{'pending':1})
        self.broker.saved_order.update(status='partially_filled',filled_quantity='1',filled_avg_price='10.00')
        self.broker.position=1
        report=paper_monitor.refresh(self.session,self.observer)
        order=report['latest_observation']['payload']['journal']['recent_orders'][-1]
        self.assertEqual((order['state'],order['filled_qty']),('partial',1))
        self.broker.saved_order.update(status='filled',filled_quantity='2',filled_avg_price='10.00')
        self.broker.position=2; self.broker.open_orders=0
        report=paper_monitor.refresh(self.session,self.observer)
        order=report['latest_observation']['payload']['journal']['recent_orders'][-1]
        self.assertEqual((order['state'],order['filled_qty'],order['position_after']),('resolved',2,2))
        self.assertEqual(len(self.broker.calls),1)
        self.assertEqual(self.observer.requests,['account','lookup','account','account'])

    def test_risk_conditions_stop_new_local_intents(self):
        for name,value,issue in [('blocked',True,'account_inactive'),('equity','9900','session_loss'),
                                 ('position',1,'position_mismatch')]:
            with self.subTest(name=name):
                paper_pilot.start(self.fixture.session,self.broker)
                old=getattr(self.broker,name); setattr(self.broker,name,value)
                report=paper_monitor.refresh(self.session,self.observer)
                self.assertIn(issue,report['latest_observation']['payload']['issues'])
                self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])
                setattr(self.broker,name,old)

    def test_changed_account_or_failed_read_stops_and_sanitizes_log(self):
        paper_pilot.start(self.fixture.session,self.broker)
        self.observer.fail=True
        report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(report['metrics']['failed_refreshes'],1)
        self.assertIn('refresh_failed',report['latest_observation']['payload']['issues'])
        self.assertNotIn('SENSITIVE_CREDENTIAL_VALUE',str(report))
        self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])
        self.observer.fail=False; self.broker.account_id='00000000-0000-4000-8000-000000000000'
        report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(report['metrics']['failed_refreshes'],2)
        self.assertIn('refresh_failed',report['latest_observation']['payload']['issues'])

    def test_sampled_metrics_and_history_survive_reconnect(self):
        paper_monitor.refresh(self.session,self.observer)
        self.broker.equity='9950'
        report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(report['metrics']['account_equity_change'],'-50')
        self.assertEqual(report['metrics']['sampled_drawdown_percent'],'0.50')
        self.assertGreaterEqual(report['metrics']['largest_observed_gap_seconds'],0)
        self.assertEqual(paper_monitor.build_report(self.session)['metrics']['observations'],2)
        self.assertNotIn('verified strategy profit',paper_monitor.format_report(report).split('Change from fixed session baseline:')[0])

    def test_same_epoch_timestamps_have_zero_gap_and_observations_use_separate_db(self):
        class Epoch(datetime):
            @classmethod
            def now(cls,tz=None): return cls(1970,1,1,tzinfo=timezone.utc)
        journal=paper_pilot._journal_path(self.session['account_id'])
        before=journal.read_bytes()
        with patch.object(paper_monitor,'datetime',Epoch):
            paper_monitor.refresh(self.session,self.observer)
            report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(journal.read_bytes(),before)
        self.assertEqual(report['metrics']['largest_observed_gap_seconds'],0)
        self.assertEqual(report['metrics']['account_as_of'],'1970-01-01T00:00:00+00:00')

    def test_read_only_marker_required(self):
        with self.assertRaisesRegex(ValueError,'GET-only'): paper_monitor.connect(self.broker)
        with self.assertRaisesRegex(ValueError,'GET-only'): paper_monitor.refresh(self.session,self.broker)

    def test_recent_order_details_bounded_but_counts_cover_all(self):
        state={'session':{'stopped':True},'intents':[{'state':'resolved','index':i} for i in range(11)]}
        summary=paper_monitor._journal_summary(state)
        self.assertEqual(summary['intent_count'],11)
        self.assertEqual(summary['state_counts'],{'resolved':11})
        self.assertEqual([row['index'] for row in summary['recent_orders']],list(range(1,11)))

    def test_reconciliation_error_pauses_with_account_data_preserved(self):
        paper_pilot.start(self.fixture.session,self.broker)
        with patch('paper_pilot.reconcile',side_effect=ValueError('SENSITIVE_ERROR_CONTEXT')):
            report=paper_monitor.refresh(self.session,self.observer)
        latest=report['latest_observation']['payload']
        self.assertFalse(latest['refresh_ok'])
        self.assertIsNotNone(latest['account'])
        self.assertIn('reconciliation_incomplete',latest['issues'])
        self.assertTrue(latest['journal']['stopped'])
        self.assertNotIn('SENSITIVE_ERROR_CONTEXT',str(report))
        self.assertFalse(self.broker.calls)

    def test_zero_account_peak_has_no_misleading_drawdown_percentage(self):
        self.broker.equity='0'
        report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(report['metrics']['account_equity_change'],'-10000')
        self.assertIsNone(report['metrics']['sampled_drawdown_percent'])
        self.assertIn('unavailable',paper_monitor.format_report(report))

    def test_account_read_time_is_separate_from_storage_time(self):
        values=iter([datetime(2026,1,5,12,0,second,tzinfo=timezone.utc) for second in (0,1,5,6)])
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None): return next(values)
        with patch.object(paper_monitor,'datetime',Clock):
            report=paper_monitor.refresh(self.session,self.observer)
        self.assertEqual(report['metrics']['account_as_of'],'2026-01-05T12:00:01+00:00')
        self.assertEqual(report['latest_observation']['observed_at'],'2026-01-05T12:00:05+00:00')


if __name__=='__main__': unittest.main()
