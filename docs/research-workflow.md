# Resumable research workflow

SignalForge's initial controlled workflow connects the existing PDF parser,
local retrieval and structured interpretation. It ends at human review. It has
no broker, risk, backtest or approval action.

## Desktop use

Install the updated dependencies once, then start the app:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Choose a PDF. Open **Structured interpretation**, leave local passage retrieval
selected and choose **Generate**. The status line shows the active step:

1. Read physical PDF pages.
2. Find relevant passages with the installed local embedding model.
3. Interpret the selected excerpts and validate the descriptive structure.
4. Stop: **ready for your review**.

Review claims and unknowns against the original PDF with **Check sources**.
Similarity, schemas and a completed workflow do not establish factual support,
faithful strategy implementation, approval or profitability. Executable-rule
proposals and the existing strategy-review/backtest steps remain separate.

After an error, follow the next action shown in the main window. **Resume
workflow** continues the last known run for the selected paper. After restarting
the app, choose the matching PDF first, then Resume and select the original
workflow JSON from `.cache/research-workflows/`. Keep its original filename.
Moving a byte-identical PDF is allowed; changing its content requires a new run.

Completed stages are reused. A stopped interpretation reconstructs the exact
excerpts from current source passage IDs and retries only interpretation. A
completed run reopens without model calls, including when Ollama is offline.
An interrupted request restarts its unfinished stage; recovery does not promise
exactly-once model calls if the process died after a response but before saving.

There are **no automatic retries**. Each stage has at most three attempts in one
workflow; an interrupted running stage consumes its attempt. After exhaustion,
Generate starts a new run without deleting the old one. Only one process can
resume a given workflow at a time; an OS lock is released on process exit.

The original full-paper interpretation remains available by unchecking local
retrieval. It does not use this recovery graph. Plain drafts, executable-rule
proposals, deterministic finance code and the manual paper pilot are unchanged.
Long-paper interpretation still does not imply long-paper rule-proposal support.

## State and persistence

`research_workflow.py` uses the
[LangGraph StateGraph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
with explicit conditional routes. Three work nodes advance once or stop. The
successful terminal state is `awaiting_review`; it never records `approved`.
LangGraph does not choose tools or call models independently.

`research_state.py` uses strict, extra-forbid Pydantic models for source identity,
retrieved selection, descriptive claims and workflow state. Existing custom
description/envelope validators remain authoritative and serialized contracts
are preserved. It validates state and stage/output consistency at boundaries.

These are **application-owned stage checkpoints**, not native LangGraph
checkpointer snapshots, interrupts, framework object deserialization or server
durable execution. The graph is rebuilt from validated local state on resume.
Checkpoint JSON is limited to 2 MB and rejects duplicate fields, nonfinite values,
invalid types and inconsistent outputs. No pickle or model-generated code runs.

Each local checkpoint includes its random run ID, PDF hash, research component
and prompt/package fingerprint, stage/status, attempt counts, extraction identity,
selected chunk IDs/context hash, embedding and interpretation model digests,
optional bound descriptive result, controlled error code and UTC update time.
It stores neither the original PDF nor raw exception text. It can contain private
AI interpretation text, so `.cache/` must stay private and Git-ignored. Clear
old checkpoints only after closing the app; they do not expire automatically.

Saves use a same-directory temporary file, flush/fsync, exclusive initial
creation and atomic replacement. The expected previous byte hash and workflow
identity reject stale writes. A per-workflow OS lock prevents overlapping app
runs. Checksums detect accidental changes, not authentic authorship or malicious
editing; checkpoint contents never grant trading authority.

On resume, SignalForge checks the PDF and research code/prompt/package identity,
rebuilds physical passages, and reconstructs selected excerpts instead of trusting
stored passage text. Before another interpretation it checks the current embedding
and generation model digests against the run. A changed identity requires a new
run. A completed historical result retains its recorded model identities without
requiring those models online. The PDF is rechecked around model work.

Errors persist only controlled stage codes. They stop advancement, and the UI
shows an app-owned recovery message. A failed checkpoint write stops the run
instead of returning an unsaved result. Worker threads send progress through a
queue; Tk widgets update only on the main thread, with stale-operation events
ignored.

Ollama uses explicit loopback clients. The graph invocation applies
[scoped tracing-off](https://kb.langchain.com/articles/2491399069-how-do-i-disable-or-toggle-langsmith-tracing-during-execution),
even when its caller enabled LangSmith tracing. LangSmith is a transitive
dependency, not an enabled telemetry integration. No global tracing/proxy/provider
environment, shared Codex configuration or authentication is changed. Langfuse
remains a separate planned opt-in feature.

## Interfaces and verification

- `start_research(pdf, checkpoint_dir=..., cache_path=..., progress=...)`
- `resume_research(pdf, checkpoint_path, cache_path=..., progress=...)`
- `load_checkpoint(path)` returns typed state and its current byte hash.
- `WorkflowProgress` contains app-owned stage metadata; `WorkflowOutcome` contains
  the unverified bound interpretation and checkpoint location.

Normal tests use synthetic PDFs and mock Ollama; they exercise the actual graph:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_research_state tests.test_research_workflow -q
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
.\.venv\Scripts\python.exe -m pip check
```

On 2026-12-10, a temporary two-page fictional research note passed a real local
workflow check. A controlled failure before the first interpretation left a
stopped checkpoint. Resume reused completed retrieval, made one real local
`qwen3.5:9b` interpretation and reached `awaiting_review` with ten descriptive
claims. Attempts were parse 1, retrieval 1, interpretation 2. The completed result
then reopened with model readiness calls blocked. Total elapsed time was 61.07
seconds. Shared Codex configuration and connection/proxy environment were
unchanged; temporary files were removed. This checks connectivity/recovery,
not semantic accuracy or a speed guarantee.

The [guided continuation](research-to-paper.md) now connects research review to
saved source-bound strategy proposals, final rule/data review, backtesting,
later-data validation and the existing manual paper-review dialog. These later
steps reuse existing components and are not additional LangGraph work nodes.
The full mapping/preflight/approval graph, semantic support evaluation and
Langfuse remain on [TODO](../TODO.md).
