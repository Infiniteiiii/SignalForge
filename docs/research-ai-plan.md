# Research AI extension plan

This plan tracks the [full requested extension](research-ai-extension-request.md)
and its [acceptance checklist](../TODO.md). It is a roadmap, not a claim that
the planned stack is implemented.

## Verified starting point

SignalForge already extracts text with physical PDF page labels, calls the
local `qwen3.5:9b` Ollama endpoint, and checks descriptive claims using a custom
validated JSON schema in `strategy_spec.py`. Suggested pages and model claims
remain unverified. Existing human review, deterministic backtesting and saved
results are separate from AI interpretation. The project also has a manually
confirmed paper pilot; this extension adds no broker execution.

The current requirements list PyMuPDF and tzdata. A project-venv module check
found no `langgraph`, `pydantic`, `langfuse`, `chromadb`, `faiss` or
`sentence_transformers`. No embedding/index integration or semantic retrieval
pipeline was found at that starting checkpoint. Local embedding retrieval has
since been added using the standard library and Ollama; see below. Verify the
environment and project state again when work resumes; installed packages can change.

## Dependency order

1. **Evaluation baseline — implemented (2026-12-08).** Added small, traceable labelled
   fixtures, deterministic checks and an opt-in Ollama evaluation with typed
   result records. [Measured results](evaluation-results.md) record the initial
   run; denominators and failure categories are defined in the methodology. Keyword matching is an observable proxy, not semantic accuracy.
2. **Source evidence — implemented first slice (2026-12-08).** Added bounded,
   page-local chunks and exact-location bindings for user review, preserving
   the original PDF/strategy APIs. [Source evidence](source-evidence.md) records
   the limits: location checks and human labels do not establish semantic support.
   Automatic claim grounding/rejection and use of evidence in model proposals remain planned.
3. **Local retrieval — initial implementation.** Local `embeddinggemma:300m`
   embeddings, a project-local SQLite cache and exact cosine ranking provide
   attributed candidates to bounded excerpt interpretation. See the
   [decision, measured smoke check and limits](local-retrieval.md). Retrieval
   quality and semantic claim support remain unproven; candidates stay untrusted.
4. **Controlled graph.** Integrate LangGraph around explicit typed state and
   existing validated components. Include ingestion, parsing, retrieval,
   hypothesis and rule extraction, spec mapping, Pydantic boundary validation preserving existing contracts,
   source-evidence review, deterministic preflight, and human approval. Define
   bounded retries, conditional transitions, errors, checkpoints and stops.
   Nothing invalid, incomplete or unsupported advances automatically.
5. **Optional observability.** Add opt-in Langfuse instrumentation with an
   experiment ID and a documented allowlist of safe metadata. Default to no
   sensitive paper content, credentials or financial account information in
   telemetry. Trace failures must not affect deterministic research/risk paths.
6. **Expanded evaluation.** Add a larger manually adjudicated corpus and
   retrieval labels. Report extraction, attribution, unsupported-claim,
   schema, rejection, retrieval, completion and latency metrics with sample
   counts and failure categories. Separate reproducible deterministic tests
   from repeated stochastic model measurements.

Human review must compare claims with the actual source; a page citation,
keyword match or model judgment is not factual verification. Deterministic
preflight decides whether the implementation and data fit supported rules;
the model has no financial execution or risk authority.

## Continuity and completion

Record each completed change, source revision or hashes, commands, results,
artifacts and unresolved issues in the [progress log](implementation-progress.md).
On a new session, inspect the repository and verify artifacts and test results
before resuming; a written checkpoint is not itself proof of completion.
Keep credentials and private source content out of logs. Finish by updating
README and architecture, running targeted and existing checks, recording real
measurements and writing résumé bullets only for verified completed work.
