# SignalForge local site

This is the React, TypeScript and Tailwind interface for SignalForge. Vite
builds the static site. `web_api.py` serves it and connects to the existing
Python research and deterministic backtest modules on `127.0.0.1:8765`.

From the repository root, double-click `Start SignalForge.cmd`. It builds
the site, opens the default browser, and keeps the loopback server running
until you close its console window.

For frontend development, run `python -B web_api.py` at the repository root,
then `npm run dev` here. Vite proxies `/api` to the local Python service.
Do not bind either service to a public interface.

The site currently supports PDF import, local Ollama interpretation, human
research review, constrained rule proposal, daily CSV upload, reviewed
historical backtest, later-data validation, and supervised Alpaca paper
sessions. Paper credentials are entered only in the local Paper trading step;
the fixed paper broker endpoint, frozen limits, durable order journal and
bounded automatic policy are supplied by the existing Python engine. Connect
and refresh are read-only. Only a separately reviewed automatic-session
approval can start checks that may submit paper orders. Stop blocks new
intents but cannot cancel or close an existing order or holding. Live trading
is unavailable. Individual manual order approval remains in the older desktop
app through `Start SignalForge Desktop.cmd`.

The chart area has two distinct views. **Market chart** embeds TradingView's
Advanced Chart for a user-selected ticker in a cross-origin frame;
it contacts TradingView, which may receive ordinary browser network details.
SignalForge does not pass private PDFs, CSVs or backtest results to the widget.
Its exchange coverage and data
delay vary, and changing the symbol inside the widget does not change a
SignalForge strategy. **Saved backtest + fills** shows source-checked local
daily CSV data, simulated fills and any later-data boundary. This local chart
is the view to use when reviewing a backtest; the TradingView widget never
supplies bars or fills to the deterministic engine. The optional local chart
preview is labelled synthetic.
