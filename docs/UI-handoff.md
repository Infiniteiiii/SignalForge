# SignalForge handoff — UI work begins

## Update: local browser workspace (2026-12-16)

The owner chose a React, TypeScript and Tailwind site after reviewing the older
desktop design. The current implementation is in `web/` and `web_api.py`;
`Start SignalForge.cmd` builds and opens it on `127.0.0.1:8765`. This document
below is a historical checkpoint for the desktop interface and the project
goal. The site is now the default research interface. The older desktop app
remains available through `Start SignalForge Desktop.cmd` for supervised paper
sessions; the site does not yet connect to a broker or submit orders.

Current site screen map: **Paper** imports a PDF and requests a local Ollama
interpretation; **Strategy** shows claims, a constrained proposal and human
review before a deterministic daily backtest; **Results** reopens checked runs,
shows historical and later outcomes, and freezes validation criteria before
accepting later CSV data; **Paper trading** explains the handoff to the desktop
pilot. The chart area separates a TradingView-hosted market widget from
source-checked saved backtest bars and an explicitly synthetic design preview.
The market widget is context only and never supplies backtest bars or fills.
Full broker session controls in the site remain
future work, as do broader strategy/data adapters. Do not confuse an accepted
proposal, favorable backtest or later-data result with paper-order approval.

Updated 2026-12-15. Read this with the current repository state; it records a checkpoint, not proof that later work remains unchanged. The actual Git repository is `the SignalForge repository`. The ChatGPT project mirror's `sources/` is read-only. Do not put credentials, paper account details, private PDFs or generated datasets in Git.

## Product goal and agreed priorities

SignalForge should let a person select a research PDF, have local Ollama extract its proposed trading logic, review a constrained strategy specification, run a deterministic backtest, check later data, and then operate a separately approved Alpaca **paper** session with fixed risk limits. Live trading is future work. AI never directly controls the broker. The user wants the whole workflow to be usable; avoid getting stuck on one strategy, paper, dataset or repeated validation loops. Work in meaningful chunks without asking for routine permission.

**Current priority: redesign the desktop UI for self-service testing. Pause deeper trading/validation development while doing this.** Keep the finance, risk and broker behavior unchanged during the UI pass. Do not add more controls to the existing crowded screen. Preserve the guided sequence and the separation between research review, simulated results and paper-order authorization.

## What exists now

- Windows Python/Tkinter app in `app.py`. The single contextual Next button links PDF reading, research review/proposal, backtest, later-data validation and paper-session review. Older controls remain visible in sections and menus, with many pop-up dialogs and large raw JSON/text areas.
- Local Ollama `qwen3.5:9b` interprets papers/proposes rules; `embeddinggemma:300m` retrieves PDF passages. Local development helper is separate. Never change shared ChatGPT/Codex model, endpoint, authentication or proxy settings.
- The constrained deterministic engine handles one symbol, daily completed close/SMA signals, above/below comparisons, long/flat and next-available-bar-open simulated fills. It does not execute arbitrary generated code.
- Saved research candidates bind interpretation/proposal/source; backtest and later-data reports can be reproduced with input checks. Passing user-set validation conditions is not trading approval.
- Paper mode uses the fixed Alpaca paper endpoint, durable local journal, frozen limits, manual orders or explicitly approved app-open automation. Automation has bounded time/order/spread/size policy and read-only completion/reconciliation after its order cap. Stop blocks new intents but does not cancel orders or close holdings. No live endpoint or unattended service.
- Repository was clean on `main` at this checkpoint. The last pushed paper-session commit was `522e45c` (verify current HEAD). The owner intentionally made the GitHub repository public; never commit local data or credentials.

## Most recent end-to-end evidence and open defect

- A synthetic EXAMPLE PDF previously passed local interpretation, exact rule proposal, historical backtest, later-data check and paper-review screen with broker construction blocked and **zero orders**. Synthetic results are software integration evidence only.
- A new original research-style QQQ 5/20-day SMA PDF is at `the private ChatGPT workspace at output/pdf/SignalForge-QQQ-SMA-research-exercise.pdf`. It is an educational exercise based on a public moving-average method, not a peer-reviewed QQQ study. It makes no performance claim.
- Real QQQ IEX/raw daily data were downloaded to the private ChatGPT workspace `output\paper-test\qqq-20261215T235708432064Z`: 337 historical rows from 2025-01-14 to 2026-05-18 and 145 later rows from 2026-05-19 to 2026-12-14. The read-only Alpaca check reported an active paper account, zero positions and zero open orders at that time; recheck before any later test. Credentials were neither saved nor displayed. The later segment was already inspected before the paper was written, so mark it **already seen**.
- The QQQ paper produced 20 interpretation claims. **Blocking defect:** local rule proposer returned `supported:false` and `rules:null`, claiming that next-open execution and cash/fee/slippage assumptions cannot be represented in the rule object. Those are already supported as separate engine/simulation settings; the refusal is a model/prompt mapping error. The guided route correctly stopped before a source-linked backtest/validation/paper review. Preserve the rejected candidate; do not silently turn it into an approved one. Next logic task after UI: clarify that rule JSON covers signals only, while execution and costs are separate reviewed settings, then rerun this same PDF and check the mapping. Keep the full PDF and data unchanged for comparison.
- A separate exploratory deterministic run of the exact 5/20 SMA rules on those QQQ CSVs gave historical +22.08% (25 fills) and later **-6.18%** (10 fills), using $25,000 starting cash and 5 bps each for fees/slippage. This was not a source-linked saved validation, and the later data were already seen. Do not use these numbers to approve a paper order or tune the rule just to pass.
- No real paper order has been placed during development. The first supervised real QQQ paper test still needs a reviewed, source-linked and honestly evaluated strategy/report, a fresh paper-account check and explicit operator-chosen limits. A failed later-data check is a valid outcome, not a reason to adjust thresholds until passage.

## UI direction: make the current workflow understandable

1. Walk through `app.py` and make a simple screen map before editing. Preserve existing saved-file formats, APIs, broker controls, tests and risk limits.
2. Put the main path into four clear stages: **Paper**, **Strategy**, **Results**, **Paper trading**. Show one primary action for the current stage, its status, what input is needed next, and why progression is blocked. Keep advanced/source tools behind a clear secondary area instead of mixing them with the main actions.
3. Replace raw proposal/result JSON in the normal path with readable rule cards and concise findings. Show the original paper claim beside the proposed rule, and make missing/unsupported reasons and editable final rules clear. Keep full JSON available under Details/Export for audit.
4. Show historical and later-data outcomes together with plain language: data date ranges, known exposure status, strategy vs benchmark, fills, costs, drawdown, passed/failed conditions and what those conditions do **not** establish. Do not hide a negative later result.
5. Make the paper stage unmistakable: stopped/connected/running/reconciling status, exact symbol, account limits, order attempts, fills, remaining holdings and a visible Stop action. Distinguish Connect, Start, manual Prepare/Submit and automatic session approval. Keep the automation checkbox off by default and never imply that opening a screen sends an order.
6. Support recovery: clearly indicate existing saved proposal/backtest/validation and how to reopen one without repeating Ollama calls. Avoid deeply nested dialogs and unclear menu labels. Error messages should tell the user what failed and what action to take without exposing secrets.
7. Verify at normal Windows display scaling with a readable layout and keyboard navigation. Use hidden/fake broker UI checks and a small user walkthrough. Do not contact a real broker or submit orders merely to check appearance. Update README/screenshots after the UI behavior stabilizes.

## Other work still planned (after the UI pass)

- Fix/retest the QQQ proposer mapping error above. Validate the final rules against the paper before simulation; preserve unsupported ideas rather than forcing them into current engine features.
- Broaden rule/data support only through deliberate deterministic adapters and tests. The present engine cannot reproduce most arbitrary papers. Improve data provenance, corporate-action handling and source fidelity as separate work.
- Do a supervised, small paper-account session with a real instrument only after the full reviewed route works and the operator approves concrete limits. Inspect actual accepted/pending/partial/terminal states and positions. Paper simulation is not a profitability result.
- Remaining research extension: rule-to-evidence bindings and human-adjudicated support, later LangGraph mapping/preflight/approval transitions, opt-in private observability and a genuine human-labelled evaluation corpus. Do not claim these are finished.
- Longer term: account session transitions, operational performance attribution, safe unattended service design and separately reviewed live execution. None should be presented as available now.

## Development rules for resuming

Read `AGENTS.md`, `README.md`, `docs/research-to-paper.md`, `docs/automatic-paper.md` and the relevant source first. Keep Ollama in its separate local app client; delegate only low-risk routine work and review it. Do not give it secrets, account data or execution decisions. Use the independent Reviewer/project-progress agent for significant changes. Run focused checks and the full suite for meaningful UI changes. Review diffs and staged files for secrets because this GitHub repo is public. Commit tested milestones and push `origin/main` under the user's standing workflow; leave unfinished work local.
