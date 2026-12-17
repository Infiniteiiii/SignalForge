# SignalForge — AI-Assisted Quant Research Platform

SignalForge is a research prototype for turning academic and independent alpha
research into testable trading ideas. The intended workflow is to read a paper,
describe its trading logic in a constrained specification, backtest and validate
it, and eventually execute explicitly approved strategies through a broker with
deterministic risk limits.

## Current status

The default interface is now a **local browser site** built with React,
TypeScript and Tailwind. It imports text-based PDFs, runs the existing local
Ollama interpretation, records human research review, creates constrained
rule proposals, runs the existing deterministic daily backtest, reopens
checked saved runs with a source-labelled chart, and evaluates strictly later
daily CSVs. A separate TradingView market widget provides external chart
context for a selected ticker; it is not the backtest data source. The optional
local chart preview is synthetic and labelled as such.
The site now connects to a fixed Alpaca paper endpoint for a passing saved
validation report. It shows the paper account and holdings, supports read-only
reconciliation, and runs an explicitly approved bounded automatic paper
session using the existing Python controls. It does not support live orders.

The Windows desktop app can:

- Extract text from a selected PDF and ask a local Ollama model for a draft.
- Create, save and reopen a structured interpretation of a paper, including
  unverified claims, inferences, unknowns and suggested physical-page references,
  even when the backtester cannot execute its idea.
- Compare individual claims with physical-page passages, search by keywords,
  and save user judgments with exact quote/provenance checks.
- Retrieve source passages by meaning using a local embedding model and an
  ignored persistent vector cache; interpret bounded, attributed excerpts with
  an explicit partial-document warning.
- Save research-stage progress and resume unfinished work after an interruption;
  completed interpretations reopen without another model call and stop for review.
- Use a structured interpretation as context for an Ollama rule proposal,
  carrying unknowns into human review; run supported rules against a
  user-supplied daily OHLCV CSV.
- Record research review, save/reopen a source-bound strategy proposal, and
  retain the original AI rules separately from final human-edited backtest rules.
- Follow one contextual **Next** action from PDF reading through proposal,
  backtest, later-data validation and paper-session review.
- Automatically compare a backtest with buy and hold, show an earlier/later
  breakdown and rerun the same rules with higher illustrative costs.
- Freeze saved rules and explicit criteria, then evaluate them on a separate,
  strictly later CSV and save a reproducible validation report.
- Save a historical result and reopen it by checking its input hashes and
  reproducing the simulation and any stored comparison report. New reviewed
  candidates also check research/proposal/final-rule bindings; legacy results
  do not check their saved interpretation text, AI proposals or notes.
- Monitor an existing paper pilot with automatic GET-only account/order refresh,
  local risk stops, durable observations and a private snapshot-report export.
- Run an explicitly approved, bounded automatic paper session while the app is
  open, with fixed entry size, spread/order/time limits, reconciliation and Stop.
  At the order cap it switches to read-only completion until the existing order
  and position are reconciled or the session stops/expires; a readable summary
  distinguishes acceptance, fills and remaining holdings.
- Run an explicitly confirmed manual paper limit-order pilot from a reproduced
  validation report, with fixed limits, persistent order tracking and reconciliation.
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

**Bounded app-open paper automation is implemented; live trading is not.**
Automatic orders require a separately reviewed session policy and explicit
approval; reopening never resumes orders. The manual pilot remains available
and submits only after a concrete order is prepared and separately confirmed.
`paper_broker.py`, `paper_journal.py` and `paper_pilot.py` implement this limited
pilot; `paper_automation.py` schedules no threads itself but supplies the bounded
session controller, and `paper_execution.py` excludes competing local runners
and manual submissions. `paper_monitor.py` and `monitor_store.py` add observations
and reports. See [automatic paper sessions](docs/automatic-paper.md).
The older `paper_orders.py` market-order transport remains unused.

## Architecture

```text
PDF → local interpretation → research review → saved strategy proposal
                                                ↓
                           rule/data review → historical backtest
                                                ↓
                           saved result → later-data validation
                                                ↓
                           explicit paper-session review → manual or bounded automatic paper orders
```

The local web server serves the browser interface on 127.0.0.1:8765 and calls
the existing Python research, backtest, validation, saved-run and paper-pilot
modules. `web_paper.py` holds one process-local paper session and schedules
`paper_automation.py`; it does not implement a second risk or broker engine.
Browser files and generated sources live under
Git-ignored .cache/web/. The frontend lives in web/; see its README.

`app.py` provides the desktop workflow. `paper_reader.py` extracts PDF text;
`ollama.py` calls the local model; `strategy_spec.py` validates descriptive
research records without executing them; `interpretation_handoff.py` binds the
interpretation and proposed rules to the source paper during review; `backtest.py` validates and simulates the
restricted rules; `backtest_analysis.py` adds comparisons using the same engine;
`saved_run.py` rechecks and reproduces saved results; `validation.py` freezes
saved rules and evaluates later data; and
`paper_connection.py`, `paper_market_data.py` and `paper_preview.py` support the
read-only paper-account preview. The manual pilot uses a separate, fixed
paper-only limit-order client and durable journal. Generated Python is not executed.

The optional structured-interpretation route uses `source_bundle.py` for physical
passages, `local_retrieval.py` for local embeddings/index/search, and
`research_retrieval.py` to select attributed excerpts for the existing Ollama
client. This route creates descriptive research only; it cannot approve rules,
run a simulation or submit an order.
`research_workflow.py` uses LangGraph to route those steps and `research_state.py`
adds strict Pydantic boundaries and application-owned JSON recovery checkpoints.
`research_bridge.py` connects reviewed research to the existing constrained
proposer, retains original versus final rule provenance, and saves local
candidates/results. It reuses the current deterministic engines and paper pilot.
Automation reuses the pilot signal, source, account, risk and dispatch checks;
AI output never receives broker credentials or directly submits orders.

## Local setup

The current setup is for Windows and has been exercised with Python 3.14.
Install Python, Node.js, npm and Ollama, start the Ollama service, then from the
repository directory in PowerShell run:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3.5:9b
ollama pull embeddinggemma:300m
cd web
npm install
cd ..
```

Open **Start SignalForge.cmd**. It builds the local site and opens your default
browser at http://127.0.0.1:8765. Closing its console stops the server.
For a manual launch after building the site, run:

```powershell
.\.venv\Scripts\python.exe -B web_api.py
```

In the site's **Paper trading** stage, open a saved result with passing
later-data conditions. Enter paper-only credentials and four fixed limits,
acknowledge the symbol/data mapping and dedicated account, then connect. The
connection reads the paper account, starts stopped and sends no order. A fresh
market clock, asset and quote are checked before any order-capable session
starts. Market timestamps may lead the computer by at most two seconds and
must be no more than ten seconds old. Review an exact bounded policy,
then separately approve automatic checks. The first check may send a paper
order immediately. Keep the local server open, monitor account/order state and
use **Stop new orders** to end new intents. Stop does not cancel an existing
order or flatten holdings; check Alpaca's paper dashboard when needed. Browser
reloads do not grant a new approval, and restarting the server never resumes
automation. Credentials remain only in server process memory. The website
currently offers bounded automatic orders; individual manually confirmed
orders remain in **Start SignalForge Desktop.cmd**.

The following interface instructions describe the **older desktop app**,
which remains available through **Start SignalForge Desktop.cmd**. A web
validation result alone does not authorize a paper order.

For the guided route, choose a text-based PDF and use **Next: Read paper**.
The same Next button leads through research review/proposal, reviewed backtest,
later-data validation and paper-session preparation. Backtests and validation
reports are saved locally for the next step; no save/open round trip is required.
See [the complete guided workflow](docs/research-to-paper.md) for required inputs
and remaining limitations.

The original controls remain available: choose **Read with Ollama**, then **Propose rules with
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

Before each app AI operation, `ollama_service.py` checks the installed model,
starts the local service if needed, and waits for readiness. It starts only the
installed executable, binds the child server to loopback, never downloads models
automatically, and does not modify global environment or Codex configuration.
Missing models and service errors are shown inside the app. Structured research
requests pass a JSON schema to Ollama and still validate every response locally.

Ollama is called directly at `http://127.0.0.1:11434` using `qwen3.5:9b` as
configured in `ollama.py`; it does not configure or redirect ChatGPT or Codex.
Paper text is sent to that local service. PDF figures, tables, equations and
scanned pages may not be extracted correctly; OCR and large-paper handling are
not implemented. Always compare the draft and proposed rules with the paper.

For the optional account check and preview, enter **Alpaca paper** credentials
in the app. They are used for the request and cleared from the fields, not saved
by the app. These account checks and the preview place no orders. The separate
manual pilot requires its own explicit approval before a paper-only POST.

## Manual paper pilot

Choose **Paper tools → Paper trading session** and select a saved validation report
whose stated conditions were met. Enter paper credentials in the main window,
set all four explicit limits, and confirm the research/data mapping and use of
a dedicated paper account. Connect creates or resumes the account's stopped
journal; Start enables new intents. Neither action places an order.

Prepare a whole-share order with your explicit limit price (at least $1, cents
only). The fixed rules choose buy, sell or no action using completed IEX/raw
daily bars. Only an entry from flat or full exit from long is supported. The
preview shows the symbol, side, quantity, price and signal date; separately
confirm it and select **Submit confirmed PAPER order once**. Reviews expire
after 60 seconds. Account, signal, sources, limits and freshness are checked
again before one paper-only day limit-order attempt. This is manual intraday
limit execution, not a reproduction of the backtest's next-open fills. IEX
quotes are not consolidated and orders can remain unfilled.

The frozen limits cover shares, position size, quantity × limit price, and loss
from the fixed account equity at session creation. Buys reserve 1% of cash;
this reserve is illustrative and the notional check excludes broker fees.
Sell price improvement can produce proceeds above the limit-price notional.
The loss baseline persists across restarts and is not a verified daily P&L;
transfers or outside trading can invalidate its interpretation. Do not trade
this account elsewhere while using the pilot. Account requests are separate,
so external changes can race the checks.

A new pilot requires a flat account with no open orders. One canonical journal
per account is stored under `%LOCALAPPDATA%\SignalForge\paper`, shared across
repository copies for the same Windows user/local app-data location. This is
not a distributed lock across different machines or user profiles. It binds one validation report and one fixed set of limits;
safe transitions to a different validation or new loss baseline are not yet
implemented. Do not erase or replace journals to bypass a block.

Each intent and unique client ID is committed before submission. Unknown,
pending, partial and terminal-but-unreconciled orders block further attempts.
Broker acceptance is not a fill. Use **Reconcile orders** to check cumulative
fills and the actual same-account position. Missing lookup never permits a
retry. **Stop new intents** prevents new claims only; an already committed
request may still submit or fill. Stop does not cancel orders or close positions;
manage outstanding orders and holdings in the Alpaca paper dashboard, including
when a loss limit blocks further action. **Paper tools → Stop and reconcile
existing pilot** supports recovery even if the original research files are
unavailable. It cannot submit or enable orders. Some ambiguous outcomes require
manual investigation/support before any safe continuation.

This pilot has offline fake-broker coverage. No real paper submission was made
as part of implementation verification. The separate automatic mode schedules bounded checks only while the app is
open. There is no live endpoint, automatic retry, emergency liquidation,
background service or multi-strategy execution system.

## Paper-session monitoring

Choose **Paper tools → Monitor paper session** and enter paper credentials in
the main window, or select **Monitor** inside the connected manual pilot. It
opens the existing account journal without requiring the research files.
Credentials are cleared from the fields and held only in memory while open.

The monitor performs an initial refresh. **Start watching** then repeats reads
every 30, 60 or 300 seconds, measured from completion of the previous refresh.
Refresh workers do not overlap. The separate observer client accepts GET only,
uses fixed paper/data endpoints, and has a request-count and network-time budget.
It never submits, cancels or retries a brokerage order. It reuses the existing
reconciliation logic to update cumulative order state and compare broker
positions. Account reads remain separate and can race fills/outside activity.

Inactive/blocked accounts, unexpected positions, share-limit breaches, session
losses and inconsistent reconciliation stop **new local intents**. Pending or
unknown orders remain blocked. Failed account reads or reconciliation errors
pause automatic watching; resumption is explicit. A stop cannot revoke an
already in-flight request, cancel broker orders or close a holding. Use the
paper dashboard to manage outstanding orders and positions.

**Pause watching** and closing this monitor stop future reads only; they do not
stop an otherwise running manual pilot. A read already in progress may finish
and update local state. No watching or broker connection starts automatically
when the app is reopened.

A separate local observation database lives beside the account journal under
`%LOCALAPPDATA%\SignalForge\paper`. It does not change the order-journal schema
or reset its limits/baseline. Recording is bounded to 50,000 observations, 1 MB
per observation and 64 MB of aggregate payloads. Capacity, corruption or save
errors pause monitoring and attempt a local stop; no history is automatically
deleted or overwritten. Database validation work grows with retained history.

**Export snapshot report** saves the observations and summary as private JSON
and pauses watching. It includes the account UUID, balances and recent order
records. The default `signalforge-paper-monitor*.json` names are Git-ignored;
keep renamed exports outside the repository too. Exports contain the last
recorded data, which can be historical after an error, with actual account-read
and observation timestamps. Recent details show the latest ten local intents;
state counts cover the whole order journal at each sample.

Account equity change is measured from the fixed pilot baseline and includes
unrealized marks, fees, transfers and other account activity. It is **not
verified strategy P&L**. Sampled drawdown starts at the first account observation
and misses between-sample losses; the report records observation gaps. Cumulative
filled quantities/average prices are broker-order snapshots, not a complete
execution ledger. Editable local files cannot authenticate trading history.
These reports help inspect a paper test and do not approve unattended or live
execution. Automatic paper orders require their own bounded policy approval;
monitoring never grants it. Full strategy attribution and unattended service
operation remain future work.

## Local development assistant

`tools/ollama_dev.py` is a separate, optional client for simple development
suggestions. It uses `qwen3.5:4b` at `http://localhost:11434`, connects directly
to loopback with proxies and redirects disabled, and never falls back to a cloud
provider. Start Ollama and run `ollama pull qwen3.5:4b` before use. This does not
change the model used for research papers or the Codex session.

For example, from the repository directory:

```powershell
.\.venv\Scripts\python.exe ollama_service.py --model qwen3.5:4b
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

## Checking a paper claim against its source

Choose a PDF and generate or open its **Structured interpretation**, then select
**Check sources** inside that dialog. Pick a claim to see passages from its
suggested physical PDF pages, or enter keywords and **Search all pages**. Recorded
passages appear first when revisiting a claim. Blank pages and missing citations
remain visible limitations; check the original PDF when needed.

The source viewer records a whole displayed passage with your **Supports**,
**Contradicts** or **Unclear** judgment and optional notes. Use **Record / update
judgment**, then **Save source review** to keep a durable copy. Up to five passages
can be recorded per claim; the selected judgment can be updated or removed.
Unsaved recorded findings remain in memory until the app closes. Save before
closing or replacing the review if you need to keep it.

Reopening a review requires the matching PDF and structured interpretation.
SignalForge re-extracts the file and checks the document hash, extractor version,
physical page, passage identity, character offsets and exact text. Changed
interpretations or extraction settings require review again. Existing files are
never overwritten. Exports contain selected paper text and your notes: store
these privately and outside Git. Default `signalforge-source-review*.json`
filenames are ignored.

These checks establish **where quoted text came from**, not whether it proves a
claim, matches the visual layout or authorizes a trade. Your judgments stay
separate from the original unverified claim status. They are not yet inputs to
AI proposals or backtest rules; keep the existing strategy review before running
a simulation. Search is deterministic keyword overlap, not embedding/vector or
semantic retrieval. No model, cloud service or broker is called by this feature.
See [source evidence architecture and reproduction](docs/source-evidence.md).

## Local passage retrieval

Open **Structured interpretation** and leave **Find relevant source passages
locally before interpreting** selected, then choose **Generate**. This uses the
installed `embeddinggemma:300m` for search and `qwen3.5:9b` for interpretation.
Uncheck the option to use the original full-paper interpretation. The plain
**Read with Ollama** draft remains available; the reviewed proposal continuation
is described in [the guided workflow](docs/research-to-paper.md).

The app indexes page-local passages, retrieves candidates for six research topics
and supplies at most 16 complete passages within a 45 KB context budget. The
output cites only pages supplied in that context. This can omit material rules;
a matching citation or high similarity score does not verify a claim. Read the
full paper and use **Check sources** before reviewing executable rules. Large
papers can now be interpreted from excerpts within the retrieval limits; the
later rule-proposal step still requires its existing bounded full-paper context.

The cache at `.cache/retrieval.sqlite3` stores identifiers and embedding vectors,
not raw passage or query text. Vectors can reveal information; keep the cache
private. `.cache/` and SQLite files are Git-ignored. It is rebuilt for changed
PDF/extraction/model identities. Close the app before deleting it to clear local
derived data. Models are never downloaded automatically; missing models or
service failures produce an error, with no cloud fallback or Codex changes.
See [retrieval design, limits and reproduction](docs/local-retrieval.md).

## Saved research workflow

The default **Structured interpretation → Generate** route now runs a controlled
sequence: physical-page parsing → local source retrieval → structured
interpretation/schema checks → **ready for your review**. The status line shows
the active step. It does not run a backtest, approve a strategy or place an order.

Each stage saves local progress. After a failure, use **Resume workflow** in the
same dialog. After restarting SignalForge, choose the original PDF first, then
Resume and choose its workflow JSON from `.cache/research-workflows/`. Completed
stages are reused; an interrupted model request restarts that unfinished step.
Reopening completed research rechecks its source and uses no model calls.
There are no automatic retries; each stage allows three attempts per workflow.
After that, **Generate** starts a new run while preserving the old one.

Changed PDFs, extraction settings, software/prompt versions or model identities
can require a new run. Private checkpoints contain interpretation text and source
identifiers, so keep `.cache/` outside version control. They are recovery records,
not approvals or proof that the AI interpreted the paper correctly. The original
full-paper option remains available by unchecking retrieval. See
[workflow recovery and limits](docs/research-workflow.md).

## Research AI extension and evaluation

Local embedding retrieval is now available as a bounded first implementation.
The remaining strategy-mapping/review workflow, Langfuse and broader
LLM evaluation work is tracked in [TODO.md](TODO.md), with the
[complete request](docs/research-ai-extension-request.md),
[implementation plan](docs/research-ai-plan.md) and
[checkpoint log](docs/implementation-progress.md).

The first slice adds a versioned seven-case synthetic evaluation harness and
an opt-in local model run. It reports schema guards, lexical concept coverage,
expected-page reference hits, probe flags, latency, actual available token
counts and failures. These are software/lexical probes, **not semantic accuracy,
factual source verification or trading approval**. Page-aware source passages and exact-location review are also implemented.
Local embedding retrieval now has a separate [bounded implementation](docs/local-retrieval.md).
An initial LangGraph research workflow with Pydantic boundaries is implemented.
Its later strategy-mapping/preflight/approval stages and Langfuse remain planned.
LangGraph and Pydantic are now pinned Python dependencies; the existing finance
validators and serialized strategy contracts remain authoritative.

```powershell
.\.venv\Scripts\python.exe -m evaluation.run --fixtures
.\.venv\Scripts\python.exe -m evaluation.run --live --output outputs/signalforge-research-eval.json
```

Live evaluation starts/checks the installed local model first. It sends only the
built-in synthetic snippets, makes one attempt per case and saves no responses
by default. Read the [metric definitions and reproduction guide](docs/research-evaluation.md)
and [measured results](docs/evaluation-results.md) before interpreting scores.

## Roadmap

1. Expand supported strategy/data types within the connected guided workflow
   without hiding missing assumptions.
2. Strengthen validation beyond the implemented frozen-rule later-data checks:
   data quality, unseen-data provenance and broader independent evaluations.
3. Exercise the bounded automatic paper session in a supervised paper account;
   then add carefully reviewed session transitions, broader operational handling
   and complete execution/performance attribution. Background service operation
   remains future work.
4. Only later, design and separately review any live broker execution.

The committed tests cover the local development helper, structured research
descriptions, interpretation handoff, comparison reports, report reopening and frozen-rule later-data validation, local service readiness, and the manual
paper pilot, bounded automatic sessions and session monitor using fake broker responses, plus source
passage provenance, user-review save/reopen and research-stage recovery checks.
Other components do not yet have a comprehensive test suite. Do not commit private papers,
data or credentials.
