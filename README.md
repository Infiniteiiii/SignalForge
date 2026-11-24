# SignalForge — AI-Assisted Quant Research Platform

SignalForge is a research prototype for turning academic and independent alpha
research into testable trading ideas. The intended workflow is to read a paper,
describe its trading logic in a constrained specification, backtest and validate
it, and eventually execute explicitly approved strategies through a broker with
deterministic risk limits.

## Current status

The Windows desktop app can:

- Extract text from a selected PDF and ask a local Ollama model for a draft.
- Ask Ollama for a structured rule proposal, show it for human review, and run
  supported rules against a user-supplied daily OHLCV CSV.
- Save a historical result and reopen it by checking its input hashes and
  reproducing the simulation.
- Check an Alpaca paper account and display a **read-only** preview using
  completed IEX daily bars and an explicitly entered symbol and limits.

The backtester currently handles one instrument, daily close and simple moving
averages of close, long/flat positions, and above/below feature or constant
comparisons. Signals use a completed bar and fills are simulated at the next
available CSV bar's open. Fees and slippage are illustrative. Missing market
sessions, corporate actions, source accuracy and paper fidelity are not
independently verified. A profitable simulation is not proof of profitability.

The paper preview does not submit orders or enforce its indicative limits. Its
symbol and starting-equity baseline are user assertions; the most recent close
is not a live executable quote. IEX is a single-exchange feed, not a consolidated
view, and may differ from the backtest data.

**Automated paper trading and live trading are not implemented.**
`paper_orders.py` contains a paper-only order transport for future work; it is
not connected to the app and is not a complete execution or risk system.

## Architecture

```text
PDF → text extraction → local Ollama draft and rule proposal
                              ↓
                  human review of supported rules
                              ↓
                 deterministic historical backtest
                              ↓
               saved result and read-only paper preview
```

`app.py` provides the desktop workflow. `paper_reader.py` extracts PDF text;
`ollama.py` calls the local model; `backtest.py` validates and simulates the
restricted rules; `saved_run.py` rechecks and reproduces saved results; and
`paper_connection.py`, `paper_market_data.py` and `paper_preview.py` support the
read-only paper-account preview. Generated Python is not executed.

## Local setup

The current setup is for Windows and has been exercised with Python 3.14.
Install Python with Tkinter and Ollama, start the Ollama service, then from the
repository directory in PowerShell run:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3.5:9b
```

Open **Start SignalForge.cmd**, or run:

```powershell
.\.venv\Scripts\python.exe app.py
```

Choose a text-based PDF, select **Read with Ollama**, then **Propose rules with
Ollama**. Review the proposal and assumptions before selecting **Review and
backtest**. The UTF-8 CSV columns must be exactly
`date,open,high,low,close,volume`, with dates in `YYYY-MM-DD` order.

Ollama is called directly at `http://127.0.0.1:11434` using `qwen3.5:9b` as
configured in `ollama.py`; it does not configure or redirect ChatGPT or Codex.
Paper text is sent to that local service. PDF figures, tables, equations and
scanned pages may not be extracted correctly; OCR and large-paper handling are
not implemented. Always compare the draft and proposed rules with the paper.

For the optional account check and preview, enter **Alpaca paper** credentials
in the app. They are used for the request and cleared from the fields, not saved
by the app. No broker order is placed by the interface.

## Safety and data

AI output is untrusted interpretation, not an execution instruction. The
application validates supported rule data and requires a human review before a
simulation. Unknown or unsupported ideas should remain unresolved instead of
being forced into the available rule format. The paper preview is informational;
its checks are not an operational risk engine. The fixed paper endpoint and
local model connection must remain separate from live trading and Codex
configuration.

Keep papers, market data, saved runs, credentials, databases and local models
out of Git. The ignore rules cover common locations and formats, but review
`git status` before committing: saved exports can be placed anywhere, and ignore
rules do not remove files that are already tracked.

## Roadmap

1. Expand paper extraction and supported strategy/data types without hiding
   missing assumptions.
2. Add stronger backtest validation, including costs, data quality and genuinely
   independent evaluation periods.
3. Build controlled paper execution with fresh data, persistent order
   reconciliation, deterministic risk limits, stop/restart controls and an
   explicit start decision.
4. Only later, design and separately review any live broker execution.

There is currently no committed automated test suite. Use temporary fixtures
when checking changes, and do not commit private papers, data or credentials.
