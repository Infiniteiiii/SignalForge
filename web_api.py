"""Loopback-only API for the SignalForge web workspace.

The browser receives bounded research data. Its supervised paper routes reuse
the existing deterministic pilot and never expose a live broker endpoint.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.parse import urlparse
from uuid import uuid4
from web_paper import WebPaperSession

ROOT = Path(__file__).resolve().parent
STORE = ROOT / ".cache" / "web"
PAPERS = STORE / "papers"
DATA = STORE / "data"
LATER = STORE / "later"
PLANS = STORE / "plans"
REPORT_LINKS = STORE / "report-links"
RUNS = ROOT / ".cache" / "pipeline-results"
DIST = ROOT / "web" / "dist"
MAX_PDF = 15_000_000
MAX_JSON = 40_000
MAX_CSV = 12_000_000
PAPER_CSRF = secrets.token_urlsafe(32)
PAPER_SESSION = WebPaperSession(runs=RUNS, links=REPORT_LINKS)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_record(paper_id):
    if not re.fullmatch(r"[0-9a-f]{32}", paper_id):
        raise ValueError("Invalid paper selection.")
    path = PAPERS / (paper_id + ".json")
    record = json.loads(path.read_text(encoding="utf-8"))
    pdf = PAPERS / (paper_id + ".pdf")
    if record["sha256"] != _sha(pdf):
        raise ValueError("The selected PDF changed. Import it again.")
    return record, pdf, path


def _read_json_request(handler, length):
    if handler.headers.get("Content-Type") != "application/json" or not 1 <= length <= MAX_JSON:
        raise ValueError("Send a small JSON review request.")
    return json.loads(handler.rfile.read(length))


def _safe_error(exc):
    if isinstance(exc, ValueError):
        return str(exc)[:300]
    if isinstance(exc, FileNotFoundError):
        return "The saved file is unavailable. Choose it again."
    return "The operation could not be completed. Check the local service and try again."


def _run_summary(record, validation=None):
    result = record["simulation"]
    output = {
        "paper": Path(record["paper"]["path"]).name,
        "period": [result["start_date"], result["end_date"]],
        "return_percent": result["return_percent"],
        "net_profit": result["net_profit"],
        "drawdown_percent": result["max_drawdown_percent"],
        "fills": len(result["fills"]),
        "fees": result["fees"],
        "ending_shares": result["ending_shares"],
        "rules": result["rules"],
        "assumptions": record["assumptions"],
        "benchmark": None,
        "later": None,
        "notice": result["notice"],
    }
    if record.get("analysis") and record["analysis"].get("periods"):
        period = record["analysis"]["periods"][0]
        output["benchmark"] = period["buy_and_hold"]["return_percent"]
    if validation is not None:
        later = validation["simulation"]
        output["later"] = {
            "symbol": validation["plan"]["symbol"],
            "period": [later["start_date"], later["end_date"]],
            "return_percent": later["return_percent"],
            "net_profit": later["net_profit"],
            "drawdown_percent": later["max_drawdown_percent"],
            "fills": len(later["fills"]),
            "conditions_met": validation["conditions_met"],
            "checks": validation["checks"],
            "prior_exposure": validation["later_data"]["prior_exposure"],
        }
    return output


def _load_chart(run_path):
    from backtest import _load_csv
    from saved_run import load_run
    loaded = load_run(run_path)
    record = loaded["record"]
    bars, digest = _load_csv(record["csv"]["path"])
    if digest != record["csv"]["sha256"]:
        raise ValueError("Saved chart data changed.")
    validation = None
    later_bars = []
    link = REPORT_LINKS / (Path(run_path).name + ".json")
    if link.is_file():
        from validation import load_validation
        identity = json.loads(link.read_text(encoding="utf-8"))
        report_path = RUNS / identity["name"]
        if not re.fullmatch(r"validation-[0-9a-f]{32}\.json", identity["name"]) or _sha(report_path) != identity["sha256"]:
            raise ValueError("The linked later-data report changed. Recheck the saved report.")
        validation = load_validation(report_path)
        if Path(validation["plan"]["source_run_path"]).resolve() != Path(run_path).resolve():
            raise ValueError("The later-data report belongs to another run.")
        later_bars, later_digest = _load_csv(validation["later_data"]["path"])
        if later_digest != validation["later_data"]["sha256"]:
            raise ValueError("Later chart data changed.")
    def chart_bars(items, segment):
        # Keep the browser payload bounded. Simulation summaries still cover
        # the complete data; the chart explicitly shows its displayed subset.
        return [{"time": bar["date"].isoformat(), "open": float(bar["open"]),
                 "high": float(bar["high"]), "low": float(bar["low"]),
                 "close": float(bar["close"]), "volume": bar["volume"],
                 "segment": segment} for bar in items[-1200:]]
    payload = _run_summary(record, validation)
    payload.update({
        "bars": chart_bars(bars, "historical") + chart_bars(later_bars, "later"),
        "chart_subset": len(bars) > 1200 or len(later_bars) > 1200,
        "source": (f"Historical: {Path(record['csv']['path']).name} "
                   f"({record['simulation']['start_date']} to {record['simulation']['end_date']})" +
                   (f" · Later: {Path(validation['later_data']['path']).name} "
                    f"({validation['simulation']['start_date']} to {validation['simulation']['end_date']})"
                    if validation else "")),
        "source_type": "Saved historical and later CSVs" if validation else "Saved historical CSV",
        "interval": "1 day",
        "timezone": "Not supplied by CSV",
        "markers": [{"time": fill["execution_date"], "side": fill["side"], "segment": "historical"}
                    for fill in record["simulation"]["fills"]] +
                   ([{"time": fill["execution_date"], "side": fill["side"], "segment": "later"}
                     for fill in validation["simulation"]["fills"]] if validation else []),
    })
    return payload


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Never log paths, uploads, research text or secrets.
        pass

    def _json(self, status, body):
        raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _allowed(self, mutation=False):
        host = self.headers.get("Host", "")
        if host not in {"127.0.0.1:8765", "localhost:8765"}:
            return False
        if mutation:
            origin = self.headers.get("Origin")
            if origin not in {"http://127.0.0.1:8765", "http://localhost:8765",
                              "http://127.0.0.1:5173", "http://localhost:5173"}:
                return False
        return True

    def do_GET(self):
        if not self._allowed():
            return self._json(403, {"error": "Local access only."})
        path = urlparse(self.path).path
        try:
            if path == "/api/status":
                return self._json(200, {"name": "SignalForge", "paper_orders_available": True,
                                        "live_trading_available": False, "paper_csrf": PAPER_CSRF})
            if path == "/api/paper/status":
                return self._json(200, PAPER_SESSION.status())
            if path == "/api/runs":
                names = sorted((p.name for p in RUNS.glob("backtest-*.json")), reverse=True)[:30]
                return self._json(200, {"runs": names})
            match = re.fullmatch(r"/api/runs/(backtest-[0-9a-f]{32}\.json)", path)
            if match:
                return self._json(200, _load_chart(RUNS / match.group(1)))
            match = re.fullmatch(r"/api/runs/(backtest-[0-9a-f]{32}\.json)/plan", path)
            if match:
                plan_path = PLANS / (match.group(1) + ".json")
                if not plan_path.is_file():
                    return self._json(200, {"plan": None, "later": None})
                plan = json.loads(plan_path.read_text(encoding="utf-8"))
                later_path = LATER / (match.group(1) + ".json")
                later = json.loads(later_path.read_text(encoding="utf-8")) if later_path.is_file() else None
                return self._json(200, {"plan": plan, "later": (
                    {key: later[key] for key in ("rows", "start", "end")} if later else None)})
            match = re.fullmatch(r"/api/papers/([0-9a-f]{32})", path)
            if match:
                record, _, _ = _read_record(match.group(1))
                data = record.get("data")
                return self._json(200, {"id": match.group(1), "name": record["name"],
                                        "pages": record["pages"], "spec": record.get("spec"),
                                        "proposal": record.get("proposal"),
                                        "data": ({key: data[key] for key in ("rows", "start", "end")} if data else None)})
            if path == "/":
                path = "/index.html"
            relative = Path(path.lstrip("/"))
            if not DIST.is_dir() or ".." in relative.parts:
                return self._json(404, {"error": "Build the web site first: cd web; npm run build."})
            asset = (DIST / relative).resolve()
            if not asset.is_relative_to(DIST.resolve()) or not asset.is_file():
                return self._json(404, {"error": "Page not found."})
            data = asset.read_bytes()
            mime = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
                    ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}.get(asset.suffix, "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return self._json(400, {"error": _safe_error(exc)})

    def do_POST(self):
        if not self._allowed(mutation=True):
            return self._json(403, {"error": "Local access only."})
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if path.startswith("/api/paper/"):
                if not secrets.compare_digest(self.headers.get("X-SignalForge-CSRF", ""), PAPER_CSRF):
                    return self._json(403, {"error": "Reload the local site before a paper action."})
                payload = _read_json_request(self, length)
                if path == "/api/paper/connect":
                    return self._json(200, PAPER_SESSION.connect(payload))
                if path == "/api/paper/monitor":
                    return self._json(200, PAPER_SESSION.monitor())
                if path == "/api/paper/prepare-automation":
                    return self._json(200, PAPER_SESSION.prepare_automation(payload))
                if path == "/api/paper/start-automation":
                    return self._json(200, PAPER_SESSION.start_automation(payload))
                if path == "/api/paper/stop":
                    return self._json(200, PAPER_SESSION.stop())
                if path == "/api/paper/disconnect":
                    return self._json(200, PAPER_SESSION.disconnect())
                raise ValueError("Unknown paper action.")
            if path == "/api/papers":
                if self.headers.get("Content-Type") != "application/pdf" or not 1 <= length <= MAX_PDF:
                    raise ValueError("Choose a PDF smaller than 15 MB.")
                raw = self.rfile.read(length)
                if not raw.startswith(b"%PDF-"):
                    raise ValueError("Choose a valid PDF.")
                from paper_reader import extract_pages_from_bytes
                pages = extract_pages_from_bytes(raw)
                if not any(page.strip() for page in pages):
                    raise ValueError("No text found. Scanned PDFs need OCR.")
                paper_id = uuid4().hex
                PAPERS.mkdir(parents=True, exist_ok=True)
                pdf = PAPERS / (paper_id + ".pdf")
                pdf.write_bytes(raw)
                name = Path(self.headers.get("X-File-Name", "Research paper.pdf")).name[:160]
                record = {"name": name, "sha256": _sha(pdf), "pages": len(pages)}
                (PAPERS / (paper_id + ".json")).write_text(json.dumps(record), encoding="utf-8")
                return self._json(200, {"id": paper_id, "name": name, "pages": len(pages), "spec": None})
            match = re.fullmatch(r"/api/papers/([0-9a-f]{32})/interpret", path)
            if match:
                if length != 0:
                    raise ValueError("This action takes no request body.")
                record, pdf, record_path = _read_record(match.group(1))
                from paper_reader import extract_pdf_with_page_count
                from ollama import MODEL, interpret_structured
                from ollama_service import ensure_ready
                text, count = extract_pdf_with_page_count(pdf)
                ensure_ready(MODEL)
                spec = interpret_structured(text, page_count=count)
                record["spec"] = spec
                record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                return self._json(200, {"spec": spec, "unverified": True})
            match = re.fullmatch(r"/api/papers/([0-9a-f]{32})/propose", path)
            if match:
                payload = _read_json_request(self, length)
                record, pdf, record_path = _read_record(match.group(1))
                if not record.get("spec"):
                    raise ValueError("Interpret the selected PDF first.")
                from strategy_spec import bind_strategy_spec
                from research_bridge import review_research, generate_candidate, save_candidate
                bound = bind_strategy_spec(record["spec"], source_sha256=record["sha256"], page_count=record["pages"])
                review = review_research(pdf, bound, notes=payload.get("notes"),
                                         confirmed=payload.get("confirmed"),
                                         unknowns_reviewed=payload.get("unknowns_reviewed"))
                candidate = generate_candidate(review)
                candidate_path = save_candidate(candidate)
                proposal = candidate["proposal_result"]["proposal"]
                record["candidate_path"] = str(candidate_path)
                record["proposal"] = proposal
                record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                return self._json(200, {"proposal": proposal})
            match = re.fullmatch(r"/api/papers/([0-9a-f]{32})/data", path)
            if match:
                if self.headers.get("Content-Type") != "text/csv" or not 1 <= length <= MAX_CSV:
                    raise ValueError("Choose a daily OHLCV CSV smaller than 12 MB.")
                record, _, record_path = _read_record(match.group(1))
                if not record.get("candidate_path"):
                    raise ValueError("Review and create a strategy proposal first.")
                raw = self.rfile.read(length)
                from backtest import _load_csv
                DATA.mkdir(parents=True, exist_ok=True)
                data_path = DATA / (uuid4().hex + ".csv")
                data_path.write_bytes(raw)
                try:
                    bars, digest = _load_csv(data_path)
                except Exception:
                    data_path.unlink(missing_ok=True)
                    raise
                record["data"] = {"path": str(data_path), "sha256": digest,
                                  "rows": len(bars), "start": bars[0]["date"].isoformat(),
                                  "end": bars[-1]["date"].isoformat()}
                record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                return self._json(200, record["data"])
            match = re.fullmatch(r"/api/papers/([0-9a-f]{32})/backtest", path)
            if match:
                payload = _read_json_request(self, length)
                record, pdf, record_path = _read_record(match.group(1))
                if not record.get("candidate_path") or not record.get("data"):
                    raise ValueError("Create a reviewed proposal and choose daily CSV data first.")
                from research_bridge import load_candidate, run_candidate_backtest, save_json_new
                candidate = load_candidate(record["candidate_path"], paper=pdf)
                proposal = candidate["proposal_result"]["proposal"]
                if not proposal["supported"] or proposal["missing"]:
                    raise ValueError("This proposal is unsupported or incomplete; it cannot be backtested.")
                data = record["data"]
                if _sha(data["path"]) != data["sha256"]:
                    raise ValueError("The selected CSV changed. Choose it again.")
                result = run_candidate_backtest(
                    candidate, data["path"], rules=payload.get("rules"),
                    notes=payload.get("notes"), confirmed=payload.get("confirmed"),
                    unknowns_reviewed=payload.get("unknowns_reviewed"),
                    expected_csv_sha256=data["sha256"],
                    starting_cash=payload.get("starting_cash"),
                    fee_bps=payload.get("fee_bps"),
                    slippage_bps=payload.get("slippage_bps"),
                )
                run_path = RUNS / ("backtest-" + uuid4().hex + ".json")
                save_json_new(run_path, result)
                record["run_name"] = run_path.name
                record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                return self._json(200, {"run_name": run_path.name, "result": _load_chart(run_path)})
            match = re.fullmatch(r"/api/runs/(backtest-[0-9a-f]{32}\.json)/later-data", path)
            if match:
                if self.headers.get("Content-Type") != "text/csv" or not 1 <= length <= MAX_CSV:
                    raise ValueError("Choose a later daily OHLCV CSV smaller than 12 MB.")
                from backtest import _load_csv
                from saved_run import load_run
                run_path = RUNS / match.group(1)
                if not (PLANS / (match.group(1) + ".json")).is_file():
                    raise ValueError("Freeze validation criteria before choosing later data.")
                original = load_run(run_path)["record"]["simulation"]
                LATER.mkdir(parents=True, exist_ok=True)
                data_path = LATER / (uuid4().hex + ".csv")
                data_path.write_bytes(self.rfile.read(length))
                try:
                    bars, digest = _load_csv(data_path)
                    if bars[0]["date"].isoformat() <= original["end_date"]:
                        raise ValueError("Every later date must follow the original backtest.")
                except Exception:
                    data_path.unlink(missing_ok=True)
                    raise
                data = {"path": str(data_path), "sha256": digest, "rows": len(bars),
                        "start": bars[0]["date"].isoformat(), "end": bars[-1]["date"].isoformat()}
                (LATER / (match.group(1) + ".json")).write_text(json.dumps(data), encoding="utf-8")
                return self._json(200, {key: data[key] for key in ("rows", "start", "end")})
            match = re.fullmatch(r"/api/runs/(backtest-[0-9a-f]{32}\.json)/validate", path)
            if match:
                payload = _read_json_request(self, length)
                from validation import evaluate_plan
                run_path = RUNS / match.group(1)
                plan = json.loads((PLANS / (match.group(1) + ".json")).read_text(encoding="utf-8"))
                data = json.loads((LATER / (match.group(1) + ".json")).read_text(encoding="utf-8"))
                if _sha(data["path"]) != data["sha256"]:
                    raise ValueError("Later CSV changed. Choose it again.")
                report = evaluate_plan(
                    plan, data["path"], same_instrument_source=payload.get("same_instrument_source"),
                    prior_exposure=payload.get("prior_exposure"),
                )
                report_path = RUNS / ("validation-" + uuid4().hex + ".json")
                from research_bridge import save_json_new
                save_json_new(report_path, report)
                REPORT_LINKS.mkdir(parents=True, exist_ok=True)
                (REPORT_LINKS / (match.group(1) + ".json")).write_text(
                    json.dumps({"name": report_path.name, "sha256": _sha(report_path)}), encoding="utf-8")
                return self._json(200, {"result": _load_chart(run_path)})
            match = re.fullmatch(r"/api/runs/(backtest-[0-9a-f]{32}\.json)/plan", path)
            if match:
                payload = _read_json_request(self, length)
                plan_path = PLANS / (match.group(1) + ".json")
                if plan_path.exists():
                    raise ValueError("Criteria are already frozen for this run. Open the plan or use another reviewed run.")
                from validation import create_plan
                plan = create_plan(
                    RUNS / match.group(1), symbol=payload.get("symbol"),
                    min_bars=payload.get("min_bars"),
                    min_roundtrips=payload.get("min_roundtrips"),
                    max_drawdown=payload.get("max_drawdown"),
                )
                from research_bridge import save_json_new
                save_json_new(plan_path, plan)
                return self._json(200, {"plan": plan})
            raise ValueError("Unknown local action.")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return self._json(400, {"error": _safe_error(exc)})


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("SignalForge local site: http://127.0.0.1:8765")
    if "--open" in sys.argv[1:]:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open("http://127.0.0.1:8765")).start()
    try:
        server.serve_forever()
    finally:
        PAPER_SESSION.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
