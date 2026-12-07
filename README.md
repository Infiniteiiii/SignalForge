# SignalForge — AI-Assisted Quant Research Platform

SignalForge is a research prototype for turning academic and independent alpha
research into testable trading ideas. The intended workflow is to read a paper,
describe its trading logic in a constrained specification, backtest and validate
it, and eventually execute explicitly approved strategies through a broker with
deterministic risk limits.

## Current status

The Windows desktop app can:

- Extract text from a selected PDF and ask a local Ollama model for a draft.
- Create, save and reopen a structured interpretation of a paper, including
  unverified claims, inferences, unknowns and suggested physical-page references,
  even when the backtester cannot execute its idea.
- Use a structured interpretation as context for an Ollama rule proposal,
  carrying unknowns into human review; run supported rules against a
  user-supplied daily OHLCV CSV.
- Automatically compare a backtest with buy and hold, show an earlier/later
  breakdown and rerun the same rules with higher illustrative costs.
- Freeze saved rules and explicit criteria, then evaluate them on a separate,
  strictly later CSV and save a reproducible validation report.
- Save a historical result and reopen it by checking its input hashes and
  reproducing the simulation and any stored comparison report. Saved interpretation text, AI proposals and
  review notes are not checked for changes when reopened.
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
`ollama.py` calls the local model; `strategy_spec.py` validates descriptive
research records without executing them; `interpretation_handoff.py` binds the
interpretation and proposed rules to the source paper during review; `backtest.py` validates and simulates the
restricted rules; `backtest_analysis.py` adds comparisons using the same engine;
`saved_run.py` rechecks and reproduces saved results; `validation.py` freezes
saved rules and evaluates later data; and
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
Ollama**. Optionally use **Structured interpretation** to create or reopen a
descriptive record before proposing rules. When present, it is passed as context
for the proposal and its unknowns are shown during review. Suggested pages and
claims need human review; the record does not itself create executable rules. Review the proposal and
assumptions before selecting **Review and backtest**. The UTF-8 CSV columns must be exactly
`date,open,high,low,close,volume`, with dates in `YYYY-MM-DD` order.


The result screen includes the analysis automatically; use **Results → Save backtest** to keep
it. Buy and hold buys whole shares at the second CSV row's open after the first
completed close, using the same starting cash, fees and slippage. Both strategy
and benchmark finish marked at the final close, retaining any open position;
closing liquidation costs are not charged.

For at least four CSV rows, the earlier/later breakdown splits near 70% of rows
with at least two rows per part. It carries positions and indicator history
across the split; later returns start at the preceding close. This is a
breakdown of one continuous run, **not an independent holdout**. It does not
search for parameters or establish that later data was unseen during research.
The higher-cost scenario reruns the same rules with five additional basis
points each for fees and slippage per fill, capped at the engine's 1,000-bps
limits, and reports the actual costs used. If those costs make a modeled fill
impossible, the report marks that scenario unavailable and preserves the base
result. Drawdowns use closing equity only.

Saved numerical reports are reproduced when opened; altered measurements are
rejected and explanatory text is refreshed from the current version. Older
saved results without analysis still open and can be rerun to add a report.
These comparisons do not approve a strategy for trading.


## Later-data validation

Use **Results → Validation → Run on later data**. Open an existing saved original
backtest when asked. Enter the instrument and your minimum eligible bars,
minimum completed round trips and maximum closing drawdown, then select
**Freeze criteria** before choosing the later CSV. Defaults are editable
examples, not recommended limits. Rules, starting cash, fees and slippage are
copied from the reproduced original result and cannot be edited for this check.

Choose a daily CSV whose dates are **all strictly after** the original period.
Confirm that it matches the instrument, source and adjustment conventions, and
state whether you already viewed or used it in research (unknown is allowed).
These are user statements; dates and file hashes cannot prove unseen data or
instrument identity. Changing criteria or retesting known data can overfit.

The later run starts flat with the original cash and cold indicators. It does
not carry an earlier position or signal. Eligible execution bars exclude the
indicator window; completed round trips count simulated sells that close longs.
Conditions require enough eligible bars and completed trips, positive net profit
in both base and higher-cost runs, and closing drawdown within your limit in
both runs. Limits use unrounded drawdown calculations; displays are rounded.
An unavailable higher-cost scenario cannot meet all conditions.

Save or reopen the report under **Results → Validation**. Reopening reproduces
its original run, later CSV, frozen rules, criteria and measurements. Keep both
CSVs, the original paper and original result available. The report says only
whether these user-defined conditions were met; it does **not** approve paper
or live trading, establish robustness, or certify an independent holdout.

Ollama is called directly at `http://127.0.0.1:11434` using `qwen3.5:9b` as
configured in `ollama.py`; it does not configure or redirect ChatGPT or Codex.
Paper text is sent to that local service. PDF figures, tables, equations and
scanned pages may not be extracted correctly; OCR and large-paper handling are
not implemented. Always compare the draft and proposed rules with the paper.

For the optional account check and preview, enter **Alpaca paper** credentials
in the app. They are used for the request and cleared from the fields, not saved
by the app. No broker order is placed by the interface.

## Local development assistant

`tools/ollama_dev.py` is a separate, optional client for simple development
suggestions. It uses `qwen3.5:4b` at `http://localhost:11434`, connects directly
to loopback with proxies and redirects disabled, and never falls back to a cloud
provider. Start Ollama and run `ollama pull qwen3.5:4b` before use. This does not
change the model used for research papers or the Codex session.

For example, from the repository directory:

```powershell
.\.venv\Scripts\python.exe -m tools.ollama_dev --task docstring --text "Describe a function that trims whitespace from a string."
```

Or from Python:

```python
from tools.ollama_dev import suggest

draft = suggest('helper', 'Write a small function that trims whitespace.')
```

Available tasks are `boilerplate`, `helper`, `docstring`, `comment`,
`test-draft`, `dummy-data`, `transformation`, `structured-output` and
`documentation`. The helper reads only the text explicitly passed to it; it
does not read project files, access credentials, apply edits, or run code. It
rejects common sensitive and out-of-scope markers, but **cannot reliably detect
every secret or account detail**. Supply only synthetic, non-sensitive text;
never send `.env` contents, credentials, account information or private data.
CLI arguments can appear in shell history and process listings. The client
connects only to loopback, but a locally configured Ollama server may have its
own behavior.

Use suggestions only for small tasks and review them independently. Architecture,
strategy logic, financial correctness, backtesting, broker integration, risk
controls, security and final review remain with Codex or a human reviewer.

Run the mocked development-helper tests without Ollama:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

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
2. Strengthen validation beyond the implemented frozen-rule later-data checks:
   data quality, unseen-data provenance and broader independent evaluations.
3. Build controlled paper execution with fresh data, persistent order
   reconciliation, deterministic risk limits, stop/restart controls and an
   explicit start decision.
4. Only later, design and separately review any live broker execution.

The committed tests cover the local development helper, structured research
descriptions, interpretation handoff, comparison reports, report reopening and frozen-rule later-data validation. Other components do not yet have a comprehensive test suite. Do not commit private papers,
data or credentials.
