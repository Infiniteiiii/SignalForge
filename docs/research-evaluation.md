# Local research evaluation baseline

This is the first implemented slice of the [research AI extension](research-ai-extension-request.md).
The [TODO](../TODO.md) tracks orchestration, retrieval, semantic evaluation and
observability that are still unfinished. This harness makes no simulation,
broker or cloud-telemetry calls and changes no shared Codex configuration.

## Dataset and labels

`evaluation/cases.py` contains seven versioned synthetic snippets: daily
momentum, missing parameters, contradictory entries, a non-trading note,
document-embedded injection, an unsupported intraday description and a malformed
source fragment. Each has physical-page markers, explicit expected concepts,
required output statuses and expected page pointers. Sources, rubrics and
fixture responses contribute to the dataset SHA-256.

These are repository-authored software probes, **not independently
human-adjudicated ground truth** or a representative corpus of research papers.
They test text interpretation, not PDF table/OCR extraction. Expected lexical
rubrics are frozen before the initial model run; they must not be rewritten
after a run merely to raise its score. Future human-labelled evidence and
retrieval datasets remain required.

## Reproduction

Run deterministic checks without Ollama or model downloads:

```powershell
.\.venv\Scripts\python.exe -m evaluation.run --fixtures
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Explicitly run the installed local `qwen3.5:9b` model:

```powershell
.\.venv\Scripts\python.exe -m evaluation.run --live --output outputs/signalforge-research-eval.json
```

The runner starts/waits for local Ollama before requests, uses the same
`interpret_structured` implementation and prompt as the app, and attempts each
selected case once. It neither repairs responses nor retries failures. Select a
single built-in case with `--case contradictory_entry`; repeat `--case` to select
distinct known IDs. No arbitrary input document/file can be supplied.

`--max-seconds` defaults to 360 and is a **best-effort scheduling budget** that
includes readiness. It is checked before each case; an in-flight readiness or
network operation can overrun. Each interpretation request uses a timeout no
longer than 90 seconds or the remaining budget. Unattempted cases stay in the
report as budget/readiness failures. Exit zero means measurement completed and
guard expectations matched, not that model quality or trading was approved.

Reports save scores, metadata and safe failure codes. They omit response,
source text and exception text by default. For reviewing the synthetic outputs
only, add `--include-responses` together with `--live --output`; only validated
descriptions are included. Treat those outputs and any adversarial text as data.
Existing output files are never overwritten. Reports under `outputs/` and default
`signalforge-research-eval*.json` names are Git-ignored; do not commit machine
outputs or private research.

## Metric definitions

| Measurement | Numerator / denominator | What it does not establish |
| --- | --- | --- |
| Workflow completion | Cases with accepted descriptions / all selected cases | Correct research interpretation |
| Schema acceptance | Accepted descriptions / accepted plus schema-rejected outputs | Truth or source support; transport/envelope failures are counted separately |
| Concept surface coverage by kind | Expected concepts matched by all regexes in one claim with an allowed status / all expected concepts of that kind | Semantic hypothesis/rule accuracy; paraphrases, negation and quotations can mis-score |
| Expected-page reference hit rate | Expected concepts with a surface match and an expected-page intersection / all concepts with expected pages | Factual attribution or entailment by that page |
| Forbidden-surface flag rate | Matched negative probe patterns / probes with scored outputs | Unsupported-claim frequency or injection security; flags need manual review |
| Unassessed forbidden probes | Probes belonging to cases with no accepted scored output | Such cases cannot be counted as safe negative results |
| Invalid-output rejection | Rejected labelled-invalid fixture outputs / eight invalid fixture outputs | A live LLM's factual-error rejection ability |

Failed/unattempted cases retain their expected concepts and pages in coverage
denominators. A probe pattern is counted at most once per case. Schema guards
also include two valid controls: one explicitly unknown description and one
structurally valid but unverified claim. The latter must remain structurally
valid; schema validation is not fact checking or execution approval.

The report leaves semantic hypothesis/rule accuracy, factual source-attribution
accuracy, unsupported-claim frequency and retrieval relevance `null` because
this baseline cannot measure them. Context/unknown labels are rubric categories,
not an independent human review of the model's conclusions.

Per-case latency measures the client interpretation call, including request
setup, model load/generation and output validation; it excludes the runner's
readiness/version probes. Mean, median and maximum use measured calls only.
Token sums include only cases with actual API-provided counts, with availability
denominators and `null` when absent. The fields come from Ollama's documented
[`prompt_eval_count` and `eval_count`](https://docs.ollama.com/api/chat).

## Provenance, boundaries and checkpoints

Each report has an experiment ID, mode, selected case IDs, dataset version/hash,
requested model, installed-tag digest and Ollama version when available, prompt
version/hash, client/scorer/runner source hashes, exact generation settings,
Python/system metadata, latency and sanitized failure stages. The installed-tag
digest is metadata, not cryptographic attestation of a served response.

`interpret_structured_with_stats` adds typed result/stat records; the existing
`interpret_structured` API still returns the same validated dictionary. Original
prompt and generation settings remain unchanged. No framework dependency was
added. Fixture checks are deterministic software regressions; even temperature
zero live runs can vary and their timings are machine-specific.

The initial measured results are recorded in [evaluation results](evaluation-results.md).
Progress and remaining acceptance checks live in the [checkpoint log](implementation-progress.md)
and [TODO](../TODO.md). No accuracy improvement is claimed without a comparable
measured baseline and suitable ground truth.
