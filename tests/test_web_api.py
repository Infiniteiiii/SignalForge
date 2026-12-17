"""Local-site API checks with synthetic PDFs and no Ollama or broker calls."""
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error

import pymupdf
import web_api


class LocalSiteTests(unittest.TestCase):
    def test_paper_mutation_requires_launch_token(self):
        handler = object.__new__(web_api.Handler)
        handler.path = "/api/paper/stop"
        handler.headers = {"Content-Type": "application/json", "Content-Length": "2"}
        handler.rfile = BytesIO(b"{}")
        handler._allowed = lambda mutation=False: True  # Host/origin gate tested separately.
        handler._json = lambda status, body: (status, body)
        self.assertEqual(handler.do_POST()[0], 403)
        handler.headers["X-SignalForge-CSRF"] = web_api.PAPER_CSRF
        handler.rfile = BytesIO(b"{}")
        with patch.object(web_api.PAPER_SESSION, "stop", return_value={"connected": False}) as stop:
            status, body = handler.do_POST()
            self.assertEqual(status, 200)
            self.assertFalse(body["connected"])
            stop.assert_called_once()

    def test_later_data_requires_frozen_criteria(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(web_api, "PLANS", Path(directory) / "plans"):
            class TestHandler(web_api.Handler):
                def _allowed(self, mutation=False):
                    return True  # Ephemeral test port only; gate tested separately.

            server = ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                request = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_address[1]}/api/runs/backtest-{'a' * 32}.json/later-data",
                    data=b"date,open,high,low,close,volume\n", method="POST",
                    headers={"Content-Type": "text/csv"},
                )
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(caught.exception.code, 400)
                with caught.exception as response:
                    self.assertIn("Freeze validation criteria", json.load(response)["error"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_local_host_and_origin_gate(self):
        handler = object.__new__(web_api.Handler)
        handler.headers = {"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765"}
        self.assertTrue(handler._allowed(mutation=True))
        handler.headers = {"Host": "malicious.example", "Origin": "http://malicious.example"}
        self.assertFalse(handler._allowed(mutation=True))
        handler.headers = {"Host": "127.0.0.1:8765", "Origin": "http://malicious.example"}
        self.assertFalse(handler._allowed(mutation=True))
        handler.headers = {"Host": "127.0.0.1:8765"}
        self.assertFalse(handler._allowed(mutation=True))

    def test_pdf_import_and_mocked_local_interpretation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(web_api, "PAPERS", root / "papers"):
                class TestHandler(web_api.Handler):
                    def _allowed(self, mutation=False):
                        return True  # Ephemeral test port only; gate tested above.

                server = ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{server.server_address[1]}"
                    document = pymupdf.open()
                    page = document.new_page()
                    page.insert_text((72, 72), "Synthetic moving average research example.")
                    pdf = document.tobytes()
                    document.close()
                    request = urllib.request.Request(
                        base + "/api/papers", data=pdf, method="POST",
                        headers={"Content-Type": "application/pdf", "X-File-Name": "synthetic.pdf"},
                    )
                    with urllib.request.urlopen(request, timeout=5) as response:
                        imported = json.load(response)
                    self.assertEqual(imported["name"], "synthetic.pdf")
                    self.assertEqual(imported["pages"], 1)
                    spec = {"schema_version": 1, "title": "Synthetic example",
                            "claims": [{"topic": "entry", "status": "unknown",
                                        "statement": "Entry rule is unspecified.", "pages": []}]}
                    with patch("ollama_service.ensure_ready"), patch("ollama.interpret_structured", return_value=spec):
                        request = urllib.request.Request(
                            base + "/api/papers/" + imported["id"] + "/interpret",
                            data=b"", method="POST",
                        )
                        with urllib.request.urlopen(request, timeout=5) as response:
                            interpreted = json.load(response)
                    self.assertEqual(interpreted["spec"], spec)
                    self.assertTrue((root / "papers" / (imported["id"] + ".json")).exists())
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)
