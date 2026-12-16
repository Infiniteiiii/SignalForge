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
historical backtest, later-data validation, and read-only paper-stage guidance.
It does not connect to Alpaca or place any orders. The older desktop app is
available through `Start SignalForge Desktop.cmd` for supervised paper work.

The chart displays saved source-checked daily data. Its optional preview is
clearly labelled synthetic. Neither mode supplies live prices.
