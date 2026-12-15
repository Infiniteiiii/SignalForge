# SignalForge research AI work

The [full request](docs/research-ai-extension-request.md) is the source of truth.
See the [implementation plan](docs/research-ai-plan.md) and [progress log](docs/implementation-progress.md).

## Completed foundation

- [x] Establish an evaluation baseline with a small labelled fixture dataset,
  deterministic checks, an optional local Ollama run, typed results and explicit
  metric definitions. Record the actual commands, results and limitations after
  verification; do not claim semantic accuracy from keyword coverage.
  Completed 2026-12-08: [methodology](docs/research-evaluation.md),
  [measured results](docs/evaluation-results.md), and 121 passing regression tests.

- [x] Add bounded physical-page source passages, stable document/extraction IDs,
  deterministic keyword candidates, and exact quote bindings for separate user
  judgments. Reopening re-extracts the PDF; this does not verify semantic support.
  Verified 2026-12-08: 136 regression tests and the synthetic desktop workflow.
  See [source evidence](docs/source-evidence.md).

The guided route now connects reviewed research, durable strategy proposals,
backtests and validation to paper-session review. Bounded app-open automatic
paper execution is now implemented; the next operational step is a supervised
paper-account run and inspection of actual order/fill behavior. Broader
supported rule/data coverage remains planned within that route. Langfuse, semantic claim-support review and human-adjudicated
evaluation remain open.

## Paper execution milestone

- [x] Explicit bounded automatic paper-session approval, app-open scheduling,
  shared risk/dispatch/reconciliation checks, order/time/spread limits, account
  exclusion, Stop and no automatic restart. See [automatic paper](docs/automatic-paper.md).
- [x] Automatic read-only completion after the order cap, with final order/position
  reconciliation and a readable cached outcome summary in the existing dialog.
- [ ] Supervised real paper-account session and inspection of actual fills;
  current development verification uses a fake broker and submits no real orders.
- [ ] Background/unattended service operation, automatic cancellation/flattening
  and safe transitions between account strategies/baselines remain unimplemented.

## Acceptance checklist

### 1. Controlled LangGraph workflow

- [x] Guided continuation from research review through a saved source-bound
  proposal, final human-edited rules/backtest, automatic private result/report
  saves and the existing manual paper-pilot review. Reopening new backtests
  checks candidate/final-rule provenance; legacy results stay compatible.
  This continuation reuses existing functions, not additional LangGraph nodes.
  See [research to paper](docs/research-to-paper.md).

- [x] Initial graph: reuse PDF parsing, local retrieval and structured interpretation
  with strict Pydantic state, local stage checkpoints, bounded explicit resume,
  queued progress and an `awaiting_review` stop. This adds no execution authority.
  See [workflow recovery](docs/research-workflow.md).

- [ ] Inspect and reuse the existing ingestion, interpretation, handoff,
  simulation and tests. Define typed state for ingestion, parsing, retrieval,
  hypothesis/rule extraction, specification mapping, schema validation,
  evidence review, deterministic preflight and human approval.
- [ ] Add explicit conditional transitions, bounded retries, error handling,
  checkpoints and stop conditions. Incomplete or invalid specs must stop before
  simulation; human approval remains distinct from schema or model output.
  Implemented for the initial research stages; later mapping, evidence/preflight
  and explicit approval transitions remain.
- [x] Add Pydantic boundary validation to the initial research workflow while preserving
  existing validators and serialized contracts; current `strategy_spec.py` is
  custom validation, not Pydantic. Avoid unnecessary autonomous agents.

### 2. Retrieval and evidence

- [x] Extract bounded page-aware PDF text and page-local chunks with document,
  extractor-version, physical-page and character-offset provenance. Provide a
  manual quote review and deterministic lexical candidate search.
- [x] Generate local embeddings and persist a bounded vector index. The first
  implementation uses `embeddinggemma:300m`, SQLite and exact cosine ranking,
  with explicit local-only requests, model/source identity and ignored caches.
  See [local retrieval](docs/local-retrieval.md) for the measured smoke check and limits.
- [ ] Retrieve passages for hypotheses and rules, preserve source attribution,
  and flag or reject unsupported claims before advancement. Citation/page
  references are evidence pointers, not proof: a person must verify support;
  deterministic checks remain authoritative for supported simulation rules.
  Initial candidate retrieval and excerpt-based structured interpretation are
  implemented; semantic support adjudication and automatic rule-evidence binding
  are still unfinished.

### 3. Langfuse observability

- [ ] Add opt-in experiment-linked traces for LLM requests/responses, model
  identity, prompt version, stages, retrieval, latency, token counts where
  available, failures, schema errors, retries, unsupported claims and evaluation
  results. Default to metadata rather than raw request/response content.
- [ ] Default to local/private operation and a documented telemetry allowlist;
  exclude credentials, account information and document content by default.
  Telemetry outages must not alter deterministic simulation or risk behavior.

### 4. Evaluation

- [ ] Build an independently human-adjudicated corpus with positive, negative, ambiguous,
  malformed and adversarial cases: missing parameters, contradictions, invalid
  JSON, unsupported assumptions and document-embedded prompt injection.
- [ ] Define and measure hypothesis/rule extraction, schema compliance,
  attribution, unsupported claims, retrieval relevance, latency, invalid-output
  rejection and workflow completion/failure. Distinguish deterministic
  regression checks from stochastic model evaluation; use manual adjudication
  where labels or semantic correctness require judgment.

### 5. Integration and verification

- [ ] Preserve working behavior and compatibility where practical; use typed
  interfaces, targeted unit/integration checks and the existing regression suite.
- [ ] Document architecture decisions and reproducible commands; update README;
  record actual test results, evaluation measurements and limitations. Use the
  reviewer, mapping, strategy preflight, simulation, platform feature and credit
  monitoring agents where available and appropriate; do not assume persistence.
- [ ] Add no new broker execution or live trading as part of this extension.
  Preserve the existing manual paper pilot without expanding its authority.

### 6. Credit efficiency and continuity

- [ ] Reuse existing modules, deterministic scripts and local Ollama where
  appropriate for non-sensitive work. Keep a persistent progress log and
  checkpoints that identify inputs, artifacts and verification results.
- [ ] On resumption, inspect current state and verify checkpoints and outputs
  before relying on them; never mark unfinished or unverified work complete.

### 7. Final deliverables

- [ ] Summarize implemented features, architecture, tests, labelled data,
  evaluation methods, measured results, limitations and exact reproduction.
- [ ] Write résumé bullets based only on completed, verified functionality;
  never describe planned work as completed.
