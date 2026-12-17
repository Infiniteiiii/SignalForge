"""One supervised, process-local paper session for the loopback website.

All financial decisions and submissions remain in paper_pilot and
paper_automation. This module only owns browser handoff and scheduling.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import secrets
import threading
import time
from datetime import datetime, timezone

import paper_automation
import paper_journal
import paper_pilot
from paper_broker import PaperBroker
from paper_execution import ExecutionLock
from validation import load_validation


class WebPaperSession:
    def __init__(self, *, runs: Path, links: Path, broker_factory=PaperBroker):
        self._runs = runs
        self._links = links
        self._broker_factory = broker_factory
        self._gate = threading.RLock()
        self._broker = None
        self._session = None
        self._runner = None
        self._worker = None
        self._approval = None
        self._last_account = None
        self._account_observed_at = None
        self._run_name = None
        self._stop_requested = threading.Event()
        self._stop_serial = threading.Lock()
        self._stop_generation = 0
        self._stops_pending = 0

    def _report_for_run(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"backtest-[0-9a-f]{32}\.json", name):
            raise ValueError("Choose a saved backtest result.")
        link = self._links / (name + ".json")
        identity = json.loads(link.read_text(encoding="utf-8"))
        report_name = identity["name"]
        if not isinstance(report_name, str) or not re.fullmatch(r"validation-[0-9a-f]{32}\.json", report_name):
            raise ValueError("The linked validation report is invalid.")
        path = self._runs / report_name
        if paper_pilot._sha(path) != identity["sha256"]:
            raise ValueError("The linked validation report changed.")
        report = load_validation(path)
        if Path(report["plan"]["source_run_path"]).resolve() != (self._runs / name).resolve():
            raise ValueError("The validation report belongs to another run.")
        if report["conditions_met"] is not True:
            raise ValueError("Later-data conditions were not met. Paper trading is blocked.")
        return path, report

    def connect(self, request):
        if not isinstance(request, dict) or request.get("acknowledged") is not True:
            raise ValueError("Review the instrument, data mapping and dedicated-account requirement.")
        with self._gate:
            if self._worker and self._worker.is_alive():
                raise ValueError("Stop the current automatic session first.")
            with self._stop_serial:
                generation = self._stop_generation
            # Do not discard an existing monitor/session on failed connection.
            path, report = self._report_for_run(request.get("run_name"))
            limits = json.loads(paper_journal._limits(request.get("limits")))
            broker = self._broker_factory(request.get("key"), request.get("secret"))
            account = broker.account_snapshot()
            # Connecting stops the existing journal. Never do so while another
            # SignalForge process holds the account execution lease.
            with ExecutionLock(paper_pilot._journal_path(account["account_id"])):
                session = paper_pilot.connect(path, broker, limits)
            if session["account_id"] != account["account_id"]:
                raise ValueError("The paper account changed during connection. Disconnect and inspect it.")
            # Reset an earlier Stop only after a successful new connection.
            # A Stop made during the network call must remain in force.
            with self._stop_serial:
                if generation == self._stop_generation and self._stops_pending == 0:
                    self._stop_requested.clear()
            self._broker, self._session = broker, session
            self._runner = None
            self._approval = None
            self._last_account = account
            self._account_observed_at = datetime.now(timezone.utc).isoformat()
            self._run_name = request["run_name"]
            return self.status()

    def status(self):
        with self._gate:
            if self._session is None:
                return {"connected": False, "automatic": None, "account": None,
                        "journal": None, "symbol": None, "validation_sha256": None,
                        "run_name": None, "account_observed_at": None}
            return {"connected": True, "automatic": self._runner.status() if self._runner else None,
                    "account": self._last_account, "journal": paper_pilot.status(self._session),
                    "symbol": self._session["symbol"],
                    "validation_sha256": self._session["validation_sha256"],
                    "run_name": self._run_name, "account_observed_at": self._account_observed_at}

    def monitor(self):
        with self._gate:
            if self._session is None:
                raise ValueError("Connect a paper account first.")
            observer = self._broker.observer()
            observer.begin_refresh()
            try:
                self._last_account = observer.account_snapshot()
                self._account_observed_at = datetime.now(timezone.utc).isoformat()
                # A read-only broker lookup by the original client ID is safe
                # after submission stops; unresolved outcomes stay blocked.
                if not (self._worker and self._worker.is_alive()):
                    paper_pilot.reconcile(self._session, observer)
            finally:
                observer.end_refresh()
            return self.status()

    def prepare_automation(self, policy):
        with self._gate:
            if self._session is None:
                raise ValueError("Connect a passing validated run first.")
            if self._worker and self._worker.is_alive():
                raise ValueError("An automatic session is already running.")
            normalized = paper_automation.normalize_policy(policy)
            if self._stop_requested.is_set():
                raise ValueError("Stop was requested. Reconnect before reviewing a new session.")
            frozen = paper_pilot.status(self._session)["session"]
            token = secrets.token_urlsafe(32)
            self._approval = {"token": token, "policy": normalized,
                              "prepared_monotonic": time.monotonic(),
                              "account_id": self._session["account_id"],
                              "validation_sha256": self._session["validation_sha256"],
                              "limits": frozen["limits"], "baseline": frozen["baseline"],
                              "symbol": self._session["symbol"]}
            return {key: value for key, value in self._approval.items() if key != "prepared_monotonic"}

    def start_automation(self, request):
        with self._gate:
            approval = self._approval
            self._approval = None  # one use, even if start fails
            if not isinstance(request, dict) or request.get("confirmed") is not True or not approval:
                raise ValueError("Review and explicitly approve a fresh paper policy first.")
            if not secrets.compare_digest(str(request.get("token", "")), approval["token"]):
                raise ValueError("Paper approval changed. Review it again.")
            if not 0 <= time.monotonic() - approval["prepared_monotonic"] <= 60:
                raise ValueError("Paper approval expired. Review a fresh policy.")
            if self._session is None or self._runner and self._runner.active:
                raise ValueError("The paper session changed. Review it again.")
            if self._stop_requested.is_set():
                raise ValueError("Stop was requested. Review a fresh policy before starting.")
            frozen = paper_pilot.status(self._session)["session"]
            if (frozen["limits"] != approval["limits"] or frozen["baseline"] != approval["baseline"] or
                self._session["account_id"] != approval["account_id"] or
                self._session["validation_sha256"] != approval["validation_sha256"]):
                raise ValueError("The account policy changed. Review it again.")
            runner = paper_automation.AutomatedSession(self._session, self._broker, approval["policy"])
            runner.start(confirmed=True)  # no order; tick performs the first decision
            self._runner = runner
            if self._stop_requested.is_set():
                runner.stop()
                raise ValueError("Stop was requested during startup; no checks were scheduled.")
            self._worker = threading.Thread(target=self._run, args=(runner,), daemon=True,
                                            name="SignalForge-paper-checks")
            self._worker.start()
            return self.status()

    def _run(self, runner):
        # The runner itself enforces the policy interval and both expiry clocks.
        # A short wait keeps Stop responsive and does not generate extra checks.
        try:
            while runner.active:
                runner.tick()
                if runner.active:
                    time.sleep(1)
        finally:
            if runner.active:
                runner.stop()

    def stop(self):
        # Signal first, without waiting behind a slow read-only monitor call.
        with self._stop_serial:
            self._stop_generation += 1
            self._stops_pending += 1
            self._stop_requested.set()
        try:
            runner = self._runner
            if runner:
                runner.stop()
            with self._gate:
                # A new runner may have been created while Stop waited for a
                # slow operation; never rely only on the earlier snapshot.
                self._stop_requested.set()
                if self._runner and self._runner is not runner:
                    self._runner.stop()
                self._approval = None
                if not runner and self._session:
                    paper_pilot.stop(self._session)
                return self.status()
        finally:
            with self._stop_serial:
                self._stops_pending -= 1

    def disconnect(self):
        with self._gate:
            self.stop()
            if self._worker and self._worker.is_alive():
                raise ValueError("Stop was requested. Wait for the active check to finish before disconnecting.")
            self._broker = None
            self._session = None
            self._approval = None
            self._last_account = None
            self._account_observed_at = None
            self._run_name = None
            return self.status()

    def shutdown(self):
        self.stop()
        worker = self._worker
        if worker and worker.is_alive():
            worker.join(timeout=2)
        with self._gate:
            self._broker = None
            self._session = None
