# Research AI implementation progress

## 2026-12-08 - completed evaluation foundation

- Full requested scope is preserved in [the original proposal](research-ai-extension-request.md)
  and tracked by [TODO](../TODO.md). Starting repository checkpoint: `b691bc5`.
- Inspected the existing PDF reader, custom strategy schema, Ollama client,
  simulation/paper boundaries, dependency list and tests. Reused those components.
- Added seven versioned synthetic text cases with explicit expected concepts,
  statuses and page pointers, plus ten structural guard/control fixtures.
- Added deterministic scoring, an opt-in local runner, experiment/provenance
  metadata and a typed interpretation statistics API. Original structured
  interpretation still returns the same validated dictionary and prompt/settings.
- Verified: **121 regression tests passed**; seven fixture cases completed;
  eight invalid structural outputs rejected and both valid controls accepted.
- Measured: local `qwen3.5:9b` completed **7/7** cases with one attempt per case.
  All 18 expected lexical/status probes and ten expected-page intersections
  matched; zero of five forbidden surfaces flagged. These are limited software
  probes, not semantic accuracy or a prompt-injection security guarantee.
- Mean interpretation latency: **15.84 seconds**.
  API counts were available for all seven calls. No quality improvement claim.
- Dataset hash: `a8c8035aa409d381ddd1fb26a53becfa772d92131e5817e3c7342984892c4ea6`.
  Experiment: `research-eval-20261208T210106772524Z`.
- Local ignored artifacts: `outputs/signalforge-research-eval-fixtures-initial-20261208.json`
  and `outputs/signalforge-research-eval-live-initial-20261208.json`. No raw response
  fields were saved in the live report. Source byte hashes are included there.
- Architecture/metrics/reproduction: [plan](research-ai-plan.md),
  [methodology](research-evaluation.md), [measured results](evaluation-results.md)
  and [verified résumé notes](verified-capabilities.md).
- Agents used: independent Reviewer, capabilities/client-metadata specialist,
  execution-design/documentation specialist and credit monitor. Development
  decisions stayed with native OpenAI agents; local Ollama handled synthetic
  research interpretation for evaluation, not development architecture.
- No new dependencies, LangGraph, embeddings/index, Langfuse integration,
  human-adjudicated corpus or broker execution were added. Existing broker and
  deterministic finance modules were preserved.

## 2026-12-08 - completed source-passage review foundation

- Starting repository checkpoint: `69e3ba3` (evaluation baseline and proposal TODO).
- Added bounded physical-page extraction from a single PDF byte snapshot,
  page-local windows with stable document/extraction/content IDs and lexical
  candidate search. Literal `[Page 99]` text cannot create a physical page.
- Added separate review records tied to the entire interpretation and exact
  claim/passage content. Save/reopen re-extracts the PDF and rejects changed
  pages, offsets, quotes, versions or specification. User relations remain
  unverified judgments; original claim/executable schemas are unchanged.
- Added **Structured interpretation → Check sources** without another main
  toolbar button. The viewer handles cited/blank pages, keyword search,
  whole-passage judgments, private save/reopen and stale-window edits.
- Verified: **136 regression tests passed** (15 new source/review checks), plus
  hidden desktop startup and the full synthetic-PDF review workflow. Tests
  cover exact locations, blank pages, forged page markers, changed sources,
  no-overwrite exports, per-claim limits and user-label/non-approval separation.
- Private default `signalforge-source-review*.json` exports are Git-ignored.
  No sample/private PDF, extracted text export, model request, new dependency,
  broker execution or cloud telemetry was added to the repository.
- Source and API details: [source evidence](source-evidence.md). Native Reviewer,
  Capabilities, Execution design and Credit monitor agents were used. Important
  logic remained with OpenAI agents; this deterministic feature needs no LLM.

## 2026-12-08 - completed initial local retrieval integration

- Starting checkpoint: `cd5caf7`. Added explicit loopback `/api/embed` calls,
  `embeddinggemma:300m`, a project-local SQLite vector cache and deterministic
  cosine ranking of original physical-page passages. No new Python dependencies.
- Installed the 622 MB embedding model explicitly for this milestone; the app
  itself never downloads models. The machine has approximately 32 GB RAM.
- Cached vectors bind PDF/page/chunk/extractor/model-digest/pipeline identities.
  Raw passage/query text is not cached. Corrupt/stale vectors fail closed;
  new source/model identities create new entries. No global cache eviction yet.
- Added default-on local passage retrieval inside the existing structured
  interpretation dialog. The full-paper route remains available by unchecking
  it. Fixed-topic queries are batched, context is bounded, and citations outside
  supplied pages are rejected. Recheck the PDF before and after model use.
- Saved generation notices disclose partial coverage. This does not prove
  source support, provide arbitrary strategy code or expand backtest/paper/live
  authority. The later rule proposal retains its existing full-text limits.
- Verified: **149 regression tests passed** (13 new retrieval/integration tests),
  application startup and default retrieval dialog routing passed.
- Live synthetic three-page check: weather query ranked physical page 2 first;
  768-dimensional vectors were reused. Local `qwen3.5:9b` excerpt interpretation
  returned six validated claims, 821 input/376 output tokens, 26.40 seconds for
  interpretation and 102.55 seconds for the full cold workflow. One smoke case
  establishes connectivity, not semantic accuracy or quality improvement.
- Shared Codex configuration and connection/proxy environment were unchanged.
  No private PDF/cache/credentials, raw model output or generated artifact was
  committed. The original finance, backtest and broker modules were unchanged.
- Used independent Reviewer, Execution design and Credit monitor. The separate
  local development helper supplied harmless dummy prose only, reviewed before
  use in the smoke check. Architecture/integration/review stayed with OpenAI.
- See [local retrieval](local-retrieval.md) for design, reproduction and limits.

## 2026-12-10 - completed initial resumable research workflow

- Starting checkpoint: `4d40c67`. Added an actual LangGraph-controlled sequence
  around the existing physical-page parser, local retrieval and structured
  interpretation, ending at `awaiting_review`. No simulation, broker, risk or
  strategy-approval action was added to the graph.
- Added strict Pydantic source/selection/claim/workflow boundaries while reusing
  the existing descriptive validators and envelope. Pinned `langgraph==1.3.1`
  and `pydantic==2.14.4`; this milestone introduces those dependencies.
- Application-owned bounded JSON checkpoints use atomic saves, expected-file
  hashes and per-workflow OS locks. Stage attempts persist before work; manual
  resume reuses completed stages, with three attempts per stage and no automatic
  retries. An unfinished external request can run again after a crash.
- Resume rechecks PDF/extractor/research code/prompt/package identity, restores
  selected passages from the current source, and pins embedding/generation
  model digests before more model work. Completed research opens without model
  calls, and remains an unverified description rather than approval.
- Added **Resume workflow** inside Structured interpretation and queued stage
  progress on the main window; stale-operation messages are ignored. Preserved
  the full-paper path and existing downstream proposal/backtest/paper behavior.
- Verified: **163 regression tests passed** in 23.252 seconds (14 new focused
  state/graph checks). `pip check` reported no broken requirements. Desktop
  startup, controls, worker progress, resume handoff and stale events passed.
- Live two-page fictional-PDF check: a controlled first interpretation failure
  persisted its position; resume reused retrieval and reached review with ten
  descriptive claims from one real `qwen3.5:9b` call. Attempts: parse 1,
  retrieve 1, interpret 2. Completed research reopened with readiness calls
  blocked. Full elapsed time: 61.07 seconds. This is recovery/connectivity
  evidence, not a semantic-accuracy or speed guarantee.
- Shared Codex configuration and connection/proxy environment stayed unchanged.
  LangSmith tracing is explicitly disabled in each graph invocation without
  changing global settings. Temporary PDFs/cache/checkpoints were removed.
- Used independent Project progress reviewer and Workflow state agents on
  native OpenAI models. Local Ollama supplied a small non-sensitive help-text
  draft for independent review; architecture, persistence, integration and final
  review stayed with OpenAI. Account usage was checked through the read-only tool.
- See [workflow recovery](research-workflow.md) for scope, reproduction and limits.

## 2026-12-10 - connected reviewed research through manual paper preparation

- Starting checkpoint: `c5f4e3a`. Reused the existing interpretation handoff,
  constrained proposer, deterministic backtest/analysis, later-data validation
  and manual paper-pilot dialogs rather than adding competing engines.
- Added source-bound research review notes/acknowledgments and durable candidate
  save/reopen under `.cache/strategy-candidates/`. Unknowns remain visible and
  unsupported candidates can persist descriptively but cannot run a backtest.
- New historical results retain the original AI proposal separately from final
  human-edited rules. Reopening verifies the optional reviewed-research/final-rule
  provenance before existing simulation reproduction; legacy results remain
  compatible. No hash or human note establishes factual support or approval.
- Added a contextual Next action: read PDF -> review research/propose -> review
  rules/data/backtest -> validate on later data -> review existing manual paper
  pilot. Historical/validation snapshots save automatically to ignored private
  `.cache/pipeline-results/`; original Save/Open controls remain available.
- Existing backtest review scrolls, captures Tk inputs before worker execution
  and retains exact configuration confirmation. Changed/failed opened artifacts
  clear the guided continuation so a stale passing report is not selected.
- A real local smoke check exposed an incorrect model refusal of close-versus-
  constant rules. Clarified the proposal prompt that SMA is optional and fixed
  numeric comparisons already are supported; did not change engine calculations.
- Verified **171 regression tests passed** in 10.616 seconds (eight new bridge
  checks); `pip check` reported no broken requirements. The complete hidden
  desktop traversal passed through the paper-review dialog with mocked model and
  broker calls; it was repeated after final small UI selection guards.
- Real local synthetic check after prompt clarification: PDF -> 12 descriptive
  claims -> supported proposal -> candidate save/reopen -> three backtest fills
  -> later validation conditions met -> fake paper connection initially stopped.
  Zero order calls; no real broker contact. Full run 37.90 seconds. Permissive
  fixture criteria/data are integration controls, not trading recommendations.
- Shared Codex configuration and global connection/proxy settings stayed
  unchanged. Temporary PDFs/data/results were removed. No new dependencies,
  engine/risk/broker/scheduler or live execution was added.
- Used independent Project progress reviewer and Workflow state specialist on
  native OpenAI models. Ollama handled application research/proposal generation;
  financial decisions, integration and review stayed with OpenAI. Account usage
  was checked through the read-only usage tool.
- See [the connected workflow](research-to-paper.md) for use and limitations.

## Bounded automatic paper sessions — 2026-12-14

The guided PDF-to-paper route now ends in a paper-session dialog offering
manual orders or explicitly approved app-open automation. The new controller
reuses the same deterministic rules, input checks, limits, durable intents and
reconciliation. It adds a finite session/order budget, spread cap, fixed entry
size, automatic full exits, a same-account OS execution lock and no auto-restart.
No live endpoint, AI execution authority, global model/config change or journal
schema migration was introduced. The strategy and validation engines were not
changed. See [implementation and usage](automatic-paper.md).

Verification: 186 tests passed in 18.936 seconds; dependency check passed.
Hidden desktop smokes exercised explicit approval, manual exclusion, one actual
controller/fake-broker submission, order-cap stop, competing-owner startup
rejection without stopping that owner, Stop and application close. Zero real
broker requests/orders. Project progress reviewer independently reviewed the
implementation and documentation; the paper-session UI agent implemented and
smoke-checked the desktop integration. Main OpenAI session retained trading/risk
decisions; no Ollama delegation was needed for this execution-sensitive work.

## Paper-session completion — 2026-12-15

The order cap now stops new submissions while retaining a bounded read-only
completion phase. It checks only existing orders and account positions, can
reconcile after market close, retains the account execution lock, and ends on
terminal reconciliation, Stop, expiry or error. The existing dialog shows
accepted/filled/reconciled state, remaining shares and observation time instead
of raw controller JSON. No strategy, backtest, broker transport or journal
schema changes. Fake-broker tests cover completion, partial cancellation,
expiry and mismatched positions; no real orders are submitted.

Verification: 189 tests passed in 15.120 seconds, dependency check passed, and
a hidden desktop check confirmed read-only completion, disabled manual trading
controls, readable order state and safe closing. Changed-file secret scan found
no matches. Project progress reviewer independently inspected code/docs and
found no blocker. No local-model delegation was used for execution logic.

## Next checkpoint

Keep the connected PDF-to-paper route central. The next operational step is a
supervised paper-account session with explicitly chosen limits, then inspect
actual order states, fills and monitoring. Broaden supported rule/data coverage
where needed. Preserve the current manual pilot and source-linked reviews. Human-adjudicated relevance/support evaluation,
the remaining graph stages and Langfuse remain planned; the entire extension is
not complete. Follow the [acceptance checklist](../TODO.md).

## Resume protocol

1. Inspect the repository and relevant instructions; confirm the current commit
   and preserve unrelated changes. A written checkpoint is not proof of completion.
2. Run the regression suite and fixture command in the methodology. Confirm
   artifact mode, dataset/prompt/source hashes and model/tag identity before
   comparing measured runs. Regenerate missing ignored reports with new names.
3. Keep stochastic model measurements separate from deterministic guard tests;
   expand human-adjudicated labels before reporting semantic accuracy.
4. Record each tested milestone here and update TODO/README after verification.

Do not record credentials, account information, raw private papers or unredacted
model prompts/responses in shared logs. Hashes detect changes; they do not prove
source authenticity or claim support.
