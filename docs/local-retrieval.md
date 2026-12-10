# Local passage retrieval

SignalForge can retrieve PDF passages by meaning and use selected excerpts for
structured interpretation. It does not verify semantic support, implement a
paper's trading rules, approve a strategy or call a broker.

## Use

Install the additional local model once:

```powershell
ollama pull embeddinggemma:300m
.\.venv\Scripts\python.exe app.py
```

Select a PDF, open **Structured interpretation**, keep **Find relevant source
passages locally before interpreting** selected and choose **Generate**. Uncheck
the option to retain the existing full-paper path. The original full-paper API,
plain draft and rule-proposal behavior remain available.

The app starts/checks Ollama, requires the installed embedding model, builds or
reuses the local index, retrieves passages for six fixed research topics, and
asks the existing local `qwen3.5:9b` model to interpret them. It performs no
automatic model downloads, retries or cloud fallback. Errors appear in the app.

The result preserves the existing descriptive schema. Its saved generation
notice records excerpt counts/pages and warns about omissions. Page citations
outside the supplied passages are rejected. The original PDF is re-extracted
and checked before and after interpretation; changed source data is discarded.
Use **Check sources** and review the full PDF before reviewing executable rules.

## Decision and boundaries

- **Embedding model:** `embeddinggemma:300m`, a 622 MB local model, successfully
  exercised on the available machine (approximately 32 GB RAM). The current
  client allowlists only this tag. Ollama provides embeddings through its
  [native embedding API](https://docs.ollama.com/api/embed); `truncate:false`
  prevents silent truncation. The installed model produced 768 dimensions.
  Its published [model information](https://ollama.com/library/embeddinggemma:300m)
  lists a 2K context window. Overlong passage errors stop retrieval.
- **Storage:** Python's built-in SQLite, normalized JSON vectors and exact
  cosine ranking. At this bounded size a separate FAISS/Chroma service and
  new Python dependencies would add installation and persistence work without
  a demonstrated need. Those alternatives were not installed or benchmarked;
  this is a small-document design choice, not a throughput comparison.
- **Candidates:** six fixed topic queries for rationale/markets, data/timing,
  entry, exit, sizing/costs and limitations. Queries are embedded in one batch.
  Include the opening passage, then round-robin ranked candidates, deduplicate
  and order by physical page/offset. Up to 16 complete passages fit within a
  45,000-byte JSON context. Small documents can include all passages. There is
  no relevance threshold, reranker, multi-document collection or semantic
  claim adjudicator. Numeric similarity is not an accuracy/confidence score.
- **Limits:** up to 512 source passages, 16 embedding inputs per batch, 4,096
  dimensions, 6 MB per HTTP response and 64 MB per cache entry. Index construction
  and each batched search have a 180-second deadline with at most 60 seconds per
  request. Interpretation retains its existing 600-second request limit. A cold
  model may take longer than subsequent cached runs; the UI remains responsive.
- **Scope:** structured interpretation can use excerpts from a paper larger
  than the existing full-text model input limit. The later executable-rule
  proposal still uses its existing full-paper context and limits. This feature
  does not imply end-to-end long-paper backtest support.

All requests use fixed loopback endpoints with proxies and redirects disabled.
The client never touches shared Codex/ChatGPT settings, auth, model providers or
global environment settings. Research remains untrusted, including embedded
instructions. Prompting and citations do not guarantee factuality or injection
resistance. Existing human review and deterministic trading boundaries remain.

## Cache identity, retention and failure

The default `.cache/retrieval.sqlite3` stores normalized vectors and canonical
metadata: PDF/page/chunk hashes, extractor/version/chunking identity, model tag,
actual installed model digest and embedding-pipeline version. It stores no raw
passages, prompts or queries. Vectors remain sensitive derived data; do not
share or commit them. Existing `.cache/` and SQLite ignore rules exclude them.

An unchanged identity reuses document vectors; queries are embedded fresh. A
changed source, extractor, chunk configuration, pipeline or model digest creates
a new entry. Model identity is checked around embedding/query operations. These
hashes detect changes; they are not authenticity or model attestation.

Only complete vector sets are committed, with vector checksum, count, order,
finite-value and dimension checks on reload. Corrupt caches stop with an error;
they are not silently accepted or replaced. Cache entries accumulate without
automatic eviction. Close all app instances and remove `.cache/retrieval.sqlite3`
to clear derived data. Concurrent first initialization can require retrying
after the other process finishes; do not delete a cache in active use.

## Interfaces and checks

- `local_retrieval.build_index(source, cache_path=..., model=MODEL)`
- `local_retrieval.search(index, query, limit=5)`
- `local_retrieval.search_many(index, queries, limit=5)`
- `research_retrieval.retrieve_context(source, cache_path=...)`
- `research_retrieval.interpret_pdf_with_retrieval(pdf, cache_path=...)`

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_local_retrieval tests.test_research_retrieval -q
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

Normal tests mock local Ollama. They cover vector/cache integrity and
invalidation, ranking, local-only failures, context budgets, page restrictions,
source changes and backward-compatible descriptive handoff. They are software
checks, not research-quality measurements.

One opt-in real smoke check on 2026-12-08 used three temporary synthetic pages
about books, rainfall and plants. The weather query ranked physical page 2 first,
document vectors were reused, and excerpt interpretation completed with six
validated descriptive claims. It used 821 input and 376 output tokens; the
interpretation took 26.40 seconds and the full cold workflow took 102.55 seconds.
The PDF/cache were temporary and removed afterward. Shared Codex configuration
and connection/proxy environment settings were unchanged. This single topical
example establishes connectivity and workflow completion, not semantic accuracy,
paper fidelity, speed guarantees or an improvement over the original baseline.

The initial [controlled research workflow](research-workflow.md) now wraps
parsing, retrieval and interpretation with LangGraph routing and local stage
recovery. Later mapping/preflight/approval stages, Langfuse, human-adjudicated
retrieval labels and semantic rule-evidence verification remain tracked in
[TODO](../TODO.md).
