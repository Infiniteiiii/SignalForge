# Verified résumé notes

Use only claims supported by the current implementation. None of the bullets
below claims production deployment, profitable trading, a human-adjudicated
accuracy benchmark, or completed LangGraph/RAG/Langfuse integration.

- Built an AI-assisted research prototype that extracts page-labelled PDF text,
  obtains schema-constrained local Ollama descriptions and keeps unverified
  interpretation separate from deterministic strategy testing and human review.
- Implemented a versioned, local LLM evaluation harness with seven synthetic
  research cases, explicit lexical/status/page rubrics and eight invalid-output
  rejection probes; recorded model/prompt/source identifiers, available token
  counts, failures and latency while omitting responses from reports by default.
- Developed and tested a manually confirmed paper-only limit-order pilot with
  persistent intent tracking, reconciliation, fixed limits and a GET-only session
  monitor. Verification used fake brokers; no real brokerage order was sent as
  part of implementation testing.

Evidence: the [initial measurements](evaluation-results.md),
[methodology](research-evaluation.md), and 121 passing regression tests for this
checkpoint. The synthetic model run completed 7/7 cases with 15.84 seconds mean
interpretation latency on the recorded local environment; that timing is not
a general performance guarantee or semantic-accuracy score.

Future technologies and stronger accuracy/production claims belong in
[TODO](../TODO.md) until implemented, measured and independently reviewed.
