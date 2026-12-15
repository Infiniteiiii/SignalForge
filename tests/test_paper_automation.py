"""Bounded automation with synthetic research and a fake broker only."""
from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

import paper_automation
import paper_execution
import paper_journal
import paper_market_data
import paper_pilot
import test_paper_pilot


class AutomationTests(unittest.TestCase):
    def setUp(self):
        fixture = test_paper_pilot.PaperPilotTests('test_stopped_start_stop_and_binding')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.broker, self.session = fixture.broker, fixture.session
        self.policy = dict(entry_shares=2, interval_seconds=30, duration_minutes=30,
                           max_orders=3, max_spread_bps='100')

    def runner(self, **updates):
        runner = paper_automation.AutomatedSession(self.session, self.broker, {**self.policy, **updates})
        self.addCleanup(runner.stop)
        return runner

    def ready(self, **updates):
        runner = self.runner(**updates)
        self.assertTrue(runner.start(confirmed=True)['active'])
        self.assertEqual(self.broker.calls, [])
        return runner

    def tick(self, runner):
        runner._next_check = 0
        return runner.tick()

    def test_explicit_approval_and_valid_bounded_policy(self):
        runner = self.runner()
        with self.assertRaises(ValueError): runner.start(confirmed=False)
        self.assertFalse(runner.active)
        for field, value in [('max_orders', 0), ('duration_minutes', 391), ('interval_seconds', 29),
                             ('entry_shares', True), ('max_spread_bps', 'NaN'), ('max_spread_bps', '101')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.runner(**{field: value})
        self.assertFalse(self.broker.calls)

    def test_one_order_budget_drains_then_completes_without_retry(self):
        runner = self.ready(max_orders=1)
        result = runner.tick()
        self.assertTrue(result['active'])
        self.assertEqual(result['status'], 'reconciling')
        self.assertFalse(result['new_orders_enabled'])
        self.assertEqual(result['orders_attempted'], 1)
        self.assertEqual(len(self.broker.calls), 1)
        self.assertEqual(self.broker.saved_order['limit_price'], '10.01')
        self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])
        self.assertTrue(runner.tick()['active'])
        self.assertEqual(len(self.broker.calls), 1)
        self.broker.saved_order.update(status='filled',filled_quantity='2',filled_avg_price='10.01')
        self.broker.position=2
        with patch('paper_pilot._decision',side_effect=AssertionError('No signals while draining')), patch.object(self.broker,'completed_bars',side_effect=AssertionError('No bars while draining')):
            result=self.tick(runner)
        self.assertEqual(result['status'],'completed')
        self.assertFalse(result['active'])
        self.assertEqual(result['orders'][0]['position_after'],2)
        self.assertIn('Reconciled shares remaining: 2',paper_automation.format_status(result))
        self.assertEqual(len(self.broker.calls),1)
        with self.assertRaises(ValueError): runner.start(confirmed=True)
        records = [json.loads(row) for row in runner._audit_path.read_text().splitlines()]
        self.assertEqual([row['event'] for row in records],
                         ['approved', 'order_authorized', 'submission_result', 'reconciling_only', 'stopped'])

    def test_hold_cadence_and_no_rearming_after_external_stop(self):
        self.broker.signal_close = '9'
        runner = self.ready()
        self.assertTrue(runner.tick()['active'])
        with patch.object(self.broker, 'completed_bars', side_effect=AssertionError('too soon')):
            self.assertTrue(runner.tick()['active'])
        paper_pilot.stop(self.session)
        self.assertFalse(runner.tick()['active'])
        self.assertFalse(self.broker.calls)

    def test_pending_partial_fill_reconciliation_and_next_daily_exit(self):
        runner = self.ready(max_orders=2)
        self.assertTrue(runner.tick()['active'])
        self.assertTrue(self.tick(runner)['active'])
        self.broker.position = 1
        self.broker.saved_order.update(status='partially_filled', filled_quantity='1', filled_avg_price='10.01')
        self.assertTrue(self.tick(runner)['active'])
        self.assertEqual(len(self.broker.calls), 1)
        self.broker.position = 2
        self.broker.saved_order.update(status='filled', filled_quantity='2', filled_avg_price='10.01')
        self.assertTrue(self.tick(runner)['active'])
        self.assertEqual(paper_pilot.status(self.session)['intents'][0]['state'], 'resolved')
        self.broker.signal_close = '9'
        # Same signal day is never replayed, even if the provider revises it.
        self.assertTrue(self.tick(runner)['active'])
        self.assertEqual(len(self.broker.calls), 1)
        original = self.broker.completed_bars
        def next_day(symbol, start):
            data = original(symbol, start)
            data['bars'][-1]['date'] = '2026-03-04'
            data['last_completed_session'] = '2026-03-04'
            data['bars_sha256'] = paper_market_data.bars_digest(data['bars'])
            return data
        with patch.object(self.broker, 'completed_bars', side_effect=next_day):
            self.assertEqual(self.tick(runner)['status'],'reconciling')
        self.assertEqual(len(self.broker.calls), 2)
        self.assertEqual((self.broker.saved_order['side'], self.broker.saved_order['quantity'],
                          self.broker.saved_order['limit_price']), ('sell', '2', '9.99'))

    def test_unknown_submission_or_missing_lookup_stops_no_retry(self):
        runner = self.ready()
        self.broker.outcome = 'timeout'
        self.assertFalse(runner.tick()['active'])
        self.assertEqual(len(self.broker.calls), 1)
        self.assertFalse(runner.tick()['active'])
        self.assertEqual(len(self.broker.calls), 1)
        self.assertEqual(paper_pilot.status(self.session)['intents'][0]['state'], 'unknown')

    def test_failed_lookup_while_pending_stops(self):
        runner = self.ready(); runner.tick()
        with patch.object(self.broker, 'lookup', return_value={'outcome': 'unknown'}):
            self.assertFalse(self.tick(runner)['active'])
        self.assertEqual(len(self.broker.calls), 1)

    def test_policy_expiry_wall_clock_and_monotonic_are_independent(self):
        for field in ('_expires_utc', '_deadline'):
            runner = self.ready()
            setattr(runner, field, datetime.now(timezone.utc)-timedelta(seconds=1) if field=='_expires_utc' else 0)
            self.assertFalse(runner.tick()['active'])
            self.assertFalse(self.broker.calls)

    def test_expiry_after_claim_blocks_post_and_leaves_intent_for_recovery(self):
        runner = self.ready(max_orders=1)
        original = paper_journal.Journal.claim_intent
        def expire(journal, **kwargs):
            result = original(journal, **kwargs)
            runner._deadline = 0
            return result
        with patch.object(paper_journal.Journal, 'claim_intent', expire):
            self.assertFalse(runner.tick()['active'])
        self.assertFalse(self.broker.calls)
        state = paper_pilot.status(self.session)
        self.assertTrue(state['session']['stopped'])
        self.assertEqual(state['intents'][0]['state'], 'unknown')

    def test_sources_spread_and_market_fail_closed(self):
        runner = self.ready(max_spread_bps='1')
        self.assertFalse(runner.tick()['active'])
        self.assertFalse(self.broker.calls)
        runner = self.ready()
        self.broker.is_open = False
        self.assertFalse(runner.tick()['active'])
        self.broker.is_open = True
        runner = self.ready()
        self.fixture.paper.write_bytes(b'changed synthetic source')
        self.assertFalse(runner.tick()['active'])
        self.assertFalse(self.broker.calls)

    def test_quote_change_during_final_refresh_does_not_chase(self):
        runner = self.ready()
        original = self.broker.snapshot
        count = 0
        def moving(symbol):
            nonlocal count
            count += 1
            snapshot = original(symbol)
            if count >= 3: snapshot['quote']['ask'] = '10.02'
            return snapshot
        with patch.object(self.broker, 'snapshot', side_effect=moving):
            self.assertFalse(runner.tick()['active'])
        self.assertFalse(self.broker.calls)

    def test_loss_while_waiting_for_fill_stops(self):
        runner = self.ready(); runner.tick()
        self.broker.equity = '9900'
        self.assertFalse(self.tick(runner)['active'])
        self.assertEqual(len(self.broker.calls), 1)

    def test_account_lease_blocks_second_runner_manual_start_dispatch_and_process(self):
        paper_pilot.start(self.session, self.broker)
        proposal = paper_pilot.prepare(self.session, self.broker, quantity=2, limit_price='10.01')
        runner = self.ready()
        other = self.runner()
        with self.assertRaises(ValueError): other.start(confirmed=True)
        self.assertFalse(paper_pilot.status(self.session)['session']['stopped'])
        with self.assertRaises(ValueError): paper_pilot.start(self.session, self.broker)
        with self.assertRaises(ValueError): paper_pilot.dispatch(proposal, self.broker, confirmed=True)
        script = ('import sys; from paper_execution import ExecutionLock\n'
                  'try:\n ExecutionLock(sys.argv[1]).acquire(); print("wrong")\n'
                  'except ValueError:\n print("blocked")')
        process = subprocess.run([sys.executable, '-B', '-c', script,
                                  str(paper_pilot._journal_path(self.session['account_id']))],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stdout.strip(), 'blocked')
        runner.stop()
        with paper_execution.ExecutionLock(paper_pilot._journal_path(self.session['account_id'])):
            pass
        self.assertFalse(self.broker.calls)

    def test_stop_during_start_cannot_reenable_automation(self):
        runner = self.runner()
        original = paper_pilot._start
        def stopped(session, broker):
            runner.stop()
            return original(session, broker)
        with patch.object(paper_pilot, '_start', side_effect=stopped), self.assertRaises(ValueError):
            runner.start(confirmed=True)
        self.assertFalse(runner.active)
        self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])
        self.assertFalse(self.broker.calls)

    def test_stop_during_running_check_and_no_overlap(self):
        runner = self.ready()
        entered, release = threading.Event(), threading.Event()
        original = paper_pilot._decision
        def blocked(*args):
            entered.set(); release.wait(5)
            return original(*args)
        with patch.object(paper_pilot, '_decision', side_effect=blocked):
            worker = threading.Thread(target=runner.tick); worker.start()
            self.assertTrue(entered.wait(5))
            runner.tick()  # No second worker enters the decision.
            runner.stop(); release.set(); worker.join(10)
            self.assertFalse(worker.is_alive())
        self.assertFalse(runner.active)
        self.assertFalse(self.broker.calls)
        self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])

    def test_audit_failure_prevents_submission(self):
        runner = self.ready()
        with patch.object(runner, '_audit', side_effect=OSError('synthetic storage failure')):
            self.assertFalse(runner.tick()['active'])
        self.assertFalse(self.broker.calls)

    def test_draining_partial_then_canceled_is_reconciled_even_after_market_close(self):
        runner=self.ready(max_orders=1); runner.tick()
        self.broker.is_open=False
        self.broker.position=1
        self.broker.saved_order.update(status='partially_filled',filled_quantity='1',filled_avg_price='10.01')
        result=self.tick(runner)
        self.assertEqual(result['status'],'reconciling')
        self.assertEqual(result['orders'][0]['filled_qty'],1)
        with self.assertRaises(ValueError): paper_pilot.start(self.session,self.broker)
        self.broker.saved_order.update(status='canceled')
        result=self.tick(runner)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['orders'][0]['position_after'],1)
        self.assertEqual(len(self.broker.calls),1)

    def test_draining_expiry_and_manual_stop_never_read_or_resubmit(self):
        runner=self.ready(max_orders=1);runner.tick();runner._deadline=0
        with patch.object(self.broker,'lookup',side_effect=AssertionError('Expired')):
            result=self.tick(runner)
        self.assertFalse(result['active']);self.assertNotEqual(result['status'],'completed')
        self.assertEqual(len(self.broker.calls),1)
        self.assertTrue(paper_pilot.status(self.session)['session']['stopped'])

    def test_draining_unknown_or_position_mismatch_does_not_claim_completion(self):
        runner=self.ready(max_orders=1);runner.tick()
        self.broker.saved_order.update(status='filled',filled_quantity='2',filled_avg_price='10.01')
        self.broker.position=1
        result=self.tick(runner)
        self.assertFalse(result['active']);self.assertNotEqual(result['status'],'completed')
        self.assertEqual(len(self.broker.calls),1)


if __name__ == '__main__':
    unittest.main()
