# Bounded automatic paper sessions

SignalForge can now take a reviewed, reproduced validation report into an
explicitly approved automatic **paper** session. This completes the app-open
PDF → research review → strategy proposal → backtest → later-data validation →
paper-order route for the engine's existing daily long/flat rules. It does not
add arbitrary generated strategy code, intraday strategies or live execution.

## Start from the guided workflow

The local website also exposes this bounded automatic PAPER route after a
passing saved later-data validation. Its Paper trading step accepts paper-only
credentials in the browser, connects in a stopped state, displays the frozen
limits and account, and requires a second review of the exact policy before
checks can start. The local Python server holds one session in memory and
schedules the existing `AutomatedSession`; it never restores approval after a
restart. **Stop new orders** remains available while account refresh is in
progress. The browser's account and order display is a snapshot; use **Refresh
account and reconcile** and the Alpaca paper dashboard to check current state.
The desktop still supplies manual per-order approval. Neither interface has
live trading.

1. Finish the reviewed backtest and later-data validation. Choose **Next: Review
   paper trading**, or **Paper tools → Paper trading session** and
   open the saved validation report. Its stated conditions must be met.
2. Enter Alpaca paper credentials in the main window. In the paper dialog,
   acknowledge the symbol/data mapping and dedicated account, enter the four
   frozen account limits, then connect. Connection is stopped and sends no order.
3. In **Automated paper session — optional**, set fixed entry shares, check interval
   (30–300 seconds), duration (1–390 minutes), maximum submission attempts (1–20)
   and maximum bid/ask spread (0–100 basis points, measured against midpoint).
   Defaults are examples, not suitable settings for every strategy or account.
4. Tick the initially unchecked authorization, then review the confirmation
   listing the validation, instrument, account limits, loss baseline and session
   policy. Approving it allows automatic paper submissions without per-order
   confirmation. Starting performs account/source checks; the subsequent
   scheduled check can submit immediately if the daily target calls for it.
5. Keep the application open. Status reports checks, submissions and stops.
   **Stop new intents** stops automatic scheduling and new claims. Use
   **Monitor** / **Reconcile orders** and the Alpaca paper dashboard to inspect
   existing orders and holdings. Neither Stop nor expiry cancels or liquidates.

The regular market must be open with fresh IEX quotes to start and operate.
Market closure or stale data stops submission mode; it does not wait overnight.
The read-only completion phase needs only account/order reads and can continue
after market close, within the same expiry.
Closing the dialog/application requests a stop and waits for active work before
closing. Restarting/reopening never restores automatic authorization. The
operator must inspect outstanding orders and approve a new session explicitly.
External journal Stop still blocks orders but cannot distinguish a new stop
from the already-stopped completion phase. Use this session's Stop to end its
read-only polling, or close the dialog. No stop automatically cancels orders.

## Deterministic execution policy

- Use the already supported rules and completed daily bars collected against the
  broker calendar. One instrument, long/flat, fixed-size entry from flat, full
  exit from long. The current daily bar is excluded.
- Buy limit = current observed IEX ask rounded down to cents; sell limit = bid
  rounded up. Prices below $1 are unsupported. No spread widening or price
  chasing: if the final checked price changes, automation stops.
- Use paper-only day limit orders. This differs from backtested next-bar-open
  execution and can leave orders unfilled. IEX is not consolidated market data.
  Alpaca documents its [paper environment](https://docs.alpaca.markets/us/docs/paper-trading)
  and [latest-quote endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotesingle-1).
- Reuse frozen share, position, notional and session-loss limits, the 1% buy cash
  reserve, source hashes, account identity and clock/quote freshness checks.
  Loss uses the original account-session equity baseline, not verified daily P&L.
- Persist the client ID before the one submission attempt. Each symbol/signal
  date can claim only one intent, including rejected/unfilled attempts. Used
  signals and HOLD outcomes do not generate repeated orders.
- Read known pending/partial orders by their original ID and reconcile cumulative
  fills and positions. No further order while unresolved. Missing lookup,
  unknown submission, changed sources, risk failure or inconsistent state stops
  automation. There is no automatic resubmit.
- Both UTC and monotonic deadlines apply before claiming and immediately before
  POST. An expired/failed final check after a claim leaves the intent blocked
  for recovery. The order budget counts persisted intents, including attempts
  whose final checks prevent POST. Reaching the cap stops new intents and enters
  read-only completion: check the original known order until its terminal
  status and position are reconciled, or until expiry, Stop or error. The
  execution lock stays held; no strategy/bar fetch or new order is allowed.
  This phase can operate after market close without a current quote. The
  screen shows cached fill quantities, average fill price and reconciled shares,
  with their observation time. Completion means reconciled, not profitable or flat.

Checks run sequentially, with the next interval measured from completion; the
GUI's other work may delay them. Stop can race an already committed/in-flight
request, which may still submit or fill. Separate account requests are not an
atomic broker snapshot. Do not trade the dedicated account elsewhere.

## Architecture and storage

`paper_automation.AutomatedSession` owns one non-resumable in-memory approval.
Constructing it performs no IO. `start(confirmed=True)` acquires the account
execution lease and checks the current inputs/account, but sends no orders.
`tick()` performs one check; `stop()` signals cancellation and stops the journal.
The desktop schedules ticks with one worker at a time. Credentials stay in the
broker object in memory and are never passed to AI or written in policy records.

`paper_pilot._decision`, `prepare` and `_dispatch` share the existing controls.
Automatic dispatch uses a policy authorization callback before claim and POST;
it does not fabricate a manual per-order confirmation. Public manual
`dispatch(..., confirmed=True)` retains its separate concrete-order approval.

`paper_execution.ExecutionLock` excludes other current-version automatic runners
and manual starts/submissions for the same canonical local account. Stop and
recovery do not need this lock. The OS releases it after a process crash. It is
not a distributed lock: another computer, user profile, older code or direct
broker activity can bypass it. Do not run them against this account concurrently.

The canonical SQLite intent journal schema is unchanged. Local approval,
authorized-order and outcome/stop events are recorded in a unique
`account-<hash>-automation-<id>.jsonl` next to the account journal under
`%LOCALAPPDATA%\SignalForge\paper`; the execution lock file stays there too.
Logs contain private account identity, source paths and policies, but no keys.
Keep them outside Git; `*.jsonl` is ignored. Logs are bounded per session and are
editable local records, not authentication or a broker-authenticated audit.
Do not delete journal files to bypass a stop or duplicate-order block.

## Verification and remaining work

Normal tests need no credentials, Ollama service or real broker. Fake-broker
tests exercise approval, HOLD/cadence, a buy/fill/later-day full exit, deduplication,
pending/partial/unknown outcomes, policy budgets, both expiry clocks, stale
sources/changed quotes, loss stops, account exclusion, stop races and audit failure.
Hidden desktop checks exercise explicit approval, scheduled submission, Stop,
window closure and coexistence with manual controls.

No real paper orders were submitted as development verification. The next step
is a supervised paper-account session during market hours with operator-chosen
limits, followed by actual fill/reconciliation inspection. Background service
operation, automatic cancellation/emergency flattening, safe strategy/baseline
transitions, broader rule/data support and live execution remain unfinished.
