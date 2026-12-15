# Guided PDF-to-paper workflow

The desktop app now connects the existing research, proposal, backtest,
validation and paper-session tools through one contextual **Next** button.
It handles the engine's current daily long/flat close/SMA and fixed-threshold
rules. It does not implement arbitrary strategies from arbitrary papers.

## Use the connected route

1. **Choose PDF → Next: Read paper.** Local Ollama creates a descriptive
   interpretation from attributed excerpts. Research-stage recovery remains in
   **Structured interpretation → Resume workflow**.
2. **Next: Review research and propose.** Compare claims and unknowns with the
   PDF, optionally inspect source passages, write review notes and explicitly
   confirm the research review. This allows a proposal, not simulation or trading.
   The existing constrained Ollama proposer receives the complete bounded paper,
   interpretation/unknowns and clearly untrusted review notes. Its prompt now
   explicitly states that SMA is optional and close-versus-constant rules are
   supported; it must not invent missing rules or numerical values.
3. **Next: Review and backtest.** Inspect/edit the exact supported declarative
   rules, choose the historical daily OHLCV CSV, enter cash/fees/slippage and
   record mapping differences and unknowns. Confirm this final configuration,
   then run the historical simulation. Edits invalidate confirmation. The
   original AI candidate and the final rules actually simulated stay separate.
4. **Next: Validate on later data.** The backtest is saved locally automatically.
   Review/freeze explicit criteria, choose a separate strictly later CSV, confirm
   instrument/source conventions and disclose previous exposure. The existing
   fixed-rule validation runs without a parameter search. The report is saved
   automatically. Failed conditions stop the guided route; passing conditions
   are not profitability proof or trading approval.
5. **Next: Review paper trading.** The paper-session dialog opens with the saved
   validation report selected. Enter paper credentials, acknowledge the
   instrument/data/dedicated-account requirements, set limits and connect.
   Connect starts stopped. Choose manual order review, or set the automatic
   session size, spread cap, duration, cadence and order cap; explicitly approve
   the displayed policy. Automatic checks may then submit paper limit orders
   without per-order confirmation. Stop and expiry prevent new intents; existing
   orders/holdings remain. See [automatic paper sessions](automatic-paper.md).
   No order is placed by Next, research, backtesting, validation or Connect.

Required inputs are a readable PDF, matching historical daily OHLCV CSV, separate
later data, explicit review/assumptions and, only at the paper stage,
Alpaca paper credentials and limits. The app does not infer a verified symbol
from CSV data. Keep original research/data sources available when reopening.

The original controls remain available. The Next button routes to existing
dialogs; it does not replace their checks. Automatic paper execution is bounded
to one approved app-open session, without restart or retries. Live execution
remains unimplemented. The existing broker client, canonical journal and frozen
risk limits remain authoritative; the execution lock also excludes concurrent
manual submissions and automatic runners on the same local account.

## Saved handoff and provenance

`research_bridge.py` reuses `prepare_handoff`, `propose_handoff` and
`verify_handoff_proposal` instead of defining another executable-rule language.
Research review notes bind the actual PDF and entire descriptive interpretation,
including unknowns. A model's `supported` field remains an unverified assertion.

The resulting candidate retains that review and the original source-bound AI
proposal. Unsupported candidates can be saved/reopened for research but cannot
enter the bridge backtester. Use **Results → Open saved strategy proposal** with
the matching PDF to continue after restarting; reopening makes no model call.
The existing handoff includes the original absolute PDF location, so moved
candidate sources require a new review rather than silent path rebinding.

New backtests retain the original candidate plus a separate final backtest review
binding the actual simulated rules, CSV hash, assumptions, notes and unknowns
acknowledgment. Final human-edited rules can differ from the candidate. Reopening
checks those bindings and reproduces the existing simulation/comparisons before
validation. Legacy results without these optional provenance fields retain their
original reproduction behavior and do not gain new AI-fidelity guarantees.

The research wrappers do not change signal calculations, modeled fills, costs
or validation criteria. Paper automation reuses the same deterministic controls
with explicit policy authorization instead of per-order manual confirmation. Source/proposal hashes and review records detect
accidental edits, not authenticity, factual support or an immutable audit history.
The underlying simulation/data limitations still apply.

## Private artifacts

- `.cache/strategy-candidates/candidate-<id>.json`: review and original proposal.
- `.cache/pipeline-results/backtest-<id>.json`: reviewed historical result.
- `.cache/pipeline-results/validation-<id>.json`: later-data validation report.

These files can contain paper interpretations, review notes, data and source
paths. `.cache/` is Git-ignored. Writes create new bounded JSON files atomically
and never overwrite an existing file. Candidate input is capped at 8 MB; result
snapshots at 50 MB. Clear old artifacts only after closing the app. Deleting
inputs/artifacts can break downstream validation/report reproduction. Manual
Save/Open controls remain available for explicit exports.

Research/model calls never receive the paper-account credential fields or broker
session. All Ollama calls continue through the application's explicit local
client. No shared ChatGPT/Codex configuration or global connection/proxy setting
is changed. No additional packages were needed for this continuation.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_research_bridge -q
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

The committed synthetic bridge integration exercises research review, durable
candidate reopen, human-edited final rules, backtest reproduction, later-data
validation and a fake broker connection. Its session remains stopped with zero
order calls. Other checks cover unsupported candidates, source changes, malformed
JSON, no-overwrite saves and altered provenance. The desktop traversal exercises
the same Next route through the existing manual paper-review screen with model
and broker calls mocked. These checks establish software integration, not
factual research accuracy or a profitable strategy.
