"""Website paper handoff uses fakes; no network or broker order is sent."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import web_paper

ACCOUNT = "11111111-1111-1111-1111-111111111111"
LIMITS = {"max_position_shares": 2, "max_order_shares": 1,
          "max_order_notional": "500", "max_session_loss": "100"}
POLICY = {"entry_shares": 1, "interval_seconds": 30, "duration_minutes": 1,
          "max_orders": 1, "max_spread_bps": "20"}


class FakeBroker:
    constructions = 0
    def __init__(self, key, secret):
        self.__class__.constructions += 1
        assert key == "PKfake" and secret == "fake-secret"
    def account_snapshot(self):
        return {"account_id": ACCOUNT, "status": "ACTIVE", "blocked": False,
                "equity": "1000", "cash": "1000", "positions": [], "open_order_count": 0}


class FakeRunner:
    starts = 0
    checks = 0
    def __init__(self, session, broker, policy):
        self.active = False
        self.policy = policy
    def start(self, *, confirmed):
        assert confirmed is True
        self.__class__.starts += 1
        self.active = True
    def tick(self):
        self.__class__.checks += 1
        self.active = False
    def status(self):
        return {"status": "stopped", "active": self.active}
    def stop(self):
        self.active = False


class WebPaperTests(unittest.TestCase):
    def test_connect_cannot_clear_stop_waiting_for_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = web_paper.WebPaperSession(runs=root, links=root, broker_factory=FakeBroker)
            session = {"account_id": ACCOUNT, "symbol": "QQQ", "validation_sha256": "a" * 64}
            journal = {"session": {"limits": LIMITS, "baseline": "1000", "stopped": True}, "intents": []}
            with patch.object(manager, "_report_for_run", return_value=(root / "validation.json", {})), \
                 patch.object(web_paper.paper_pilot, "_journal_path", return_value=root / "journal.sqlite"), \
                 patch.object(web_paper.paper_pilot, "connect", return_value=session), \
                 patch.object(web_paper.paper_pilot, "status", return_value=journal), \
                 patch.object(web_paper.paper_pilot, "stop"):
                with manager._gate:
                    stopping = threading.Thread(target=manager.stop)
                    stopping.start()
                    self.assertTrue(manager._stop_requested.wait(1))
                    manager.connect({"run_name": "backtest-" + "b" * 32 + ".json",
                                     "key": "PKfake", "secret": "fake-secret",
                                     "limits": LIMITS, "acknowledged": True})
                    self.assertTrue(manager._stop_requested.is_set())
                    self.assertEqual(manager._stops_pending, 1)
                    with self.assertRaises(ValueError):
                        manager.prepare_automation(POLICY)
                stopping.join(timeout=3)
                self.assertFalse(stopping.is_alive())
                self.assertTrue(manager._stop_requested.is_set())

    def test_stop_during_policy_review_cannot_be_cleared(self):
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = web_paper.WebPaperSession(runs=root, links=root)
            manager._session = {"account_id": ACCOUNT, "symbol": "QQQ", "validation_sha256": "a" * 64}
            manager._broker = object()
            journal = {"session": {"limits": LIMITS, "baseline": "1000", "stopped": True}, "intents": []}
            original = web_paper.paper_automation.normalize_policy
            def slow_normalize(policy):
                entered.set(); release.wait(3)
                return original(policy)
            errors = []
            def review():
                try: manager.prepare_automation(POLICY)
                except ValueError as exc: errors.append(str(exc))
            with patch.object(web_paper.paper_pilot, "status", return_value=journal), \
                 patch.object(web_paper.paper_pilot, "stop"), \
                 patch.object(web_paper.paper_automation, "normalize_policy", side_effect=slow_normalize):
                preparing = threading.Thread(target=review)
                preparing.start()
                self.assertTrue(entered.wait(2))
                stopping = threading.Thread(target=manager.stop)
                stopping.start()
                self.assertTrue(manager._stop_requested.wait(1))
                release.set()
                preparing.join(timeout=3); stopping.join(timeout=3)
                self.assertFalse(preparing.is_alive() or stopping.is_alive())
                self.assertTrue(errors)
                self.assertIsNone(manager._approval)
                with self.assertRaises(ValueError):
                    manager.prepare_automation(POLICY)

    def test_stop_signals_runner_while_account_read_is_blocked(self):
        entered, release = threading.Event(), threading.Event()
        class SlowObserver:
            def begin_refresh(self): pass
            def end_refresh(self): pass
            def account_snapshot(self):
                entered.set()
                release.wait(3)
                return {"account_id": ACCOUNT, "positions": [], "open_order_count": 0}
        class SlowBroker:
            def observer(self): return SlowObserver()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = web_paper.WebPaperSession(runs=root, links=root)
            manager._session = {"account_id": ACCOUNT, "symbol": "QQQ", "validation_sha256": "a" * 64}
            manager._broker = SlowBroker()
            runner = FakeRunner({}, None, POLICY)
            runner.active = True
            manager._runner = runner
            journal = {"session": {"limits": LIMITS, "baseline": "1000", "stopped": True}, "intents": []}
            with patch.object(web_paper.paper_pilot, "status", return_value=journal), \
                 patch.object(web_paper.paper_pilot, "reconcile", return_value=journal):
                monitor = threading.Thread(target=manager.monitor)
                monitor.start()
                self.assertTrue(entered.wait(2))
                stopped = threading.Thread(target=manager.stop)
                stopped.start()
                self.assertTrue(manager._stop_requested.wait(1))
                self.assertFalse(runner.active)  # before the slow read returns
                release.set()
                monitor.join(timeout=3); stopped.join(timeout=3)
                self.assertFalse(monitor.is_alive())
                self.assertFalse(stopped.is_alive())

    def test_connect_is_stopped_and_approval_is_one_use(self):
        FakeBroker.constructions = FakeRunner.starts = FakeRunner.checks = 0
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = {"account_id": ACCOUNT, "symbol": "QQQ", "validation_sha256": "a" * 64,
                       "validation_path": str(root / "validation.json")}
            journal = {"session": {"limits": LIMITS, "baseline": "1000", "stopped": True}, "intents": []}
            manager = web_paper.WebPaperSession(runs=root, links=root, broker_factory=FakeBroker)
            with patch.object(manager, "_report_for_run", return_value=(root / "validation.json", {})), \
                 patch.object(web_paper.paper_pilot, "_journal_path", return_value=root / "journal.sqlite"), \
                 patch.object(web_paper.paper_pilot, "connect", return_value=session) as connect, \
                 patch.object(web_paper.paper_pilot, "status", return_value=journal), \
                 patch.object(web_paper.paper_pilot, "stop"), \
                 patch.object(web_paper.paper_automation, "AutomatedSession", FakeRunner):
                connected = manager.connect({"run_name": "backtest-" + "b" * 32 + ".json",
                                             "key": "PKfake", "secret": "fake-secret",
                                             "limits": LIMITS, "acknowledged": True})
                self.assertTrue(connected["connected"])
                self.assertTrue(connected["journal"]["session"]["stopped"])
                self.assertEqual(FakeRunner.starts, 0)
                connect.assert_called_once()
                approval = manager.prepare_automation(POLICY)
                with self.assertRaises(ValueError):
                    manager.start_automation({"token": "wrong", "confirmed": True})
                with self.assertRaises(ValueError):
                    manager.start_automation({"token": approval["token"], "confirmed": True})
                approval = manager.prepare_automation(POLICY)
                manager.start_automation({"token": approval["token"], "confirmed": True})
                self.assertEqual(FakeRunner.starts, 1)
                worker = manager._worker
                self.assertIsInstance(worker, threading.Thread)
                worker.join(timeout=3)
                self.assertEqual(FakeRunner.checks, 1)
                manager.shutdown()

    def test_missing_validation_never_constructs_broker(self):
        FakeBroker.constructions = 0
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = web_paper.WebPaperSession(runs=root, links=root, broker_factory=FakeBroker)
            with self.assertRaises(FileNotFoundError):
                manager.connect({"run_name": "backtest-" + "b" * 32 + ".json",
                                 "key": "PKfake", "secret": "fake-secret",
                                 "limits": LIMITS, "acknowledged": True})
            self.assertEqual(FakeBroker.constructions, 0)


if __name__ == "__main__":
    unittest.main()
