# Initial research evaluation results

Baseline recorded on 2026-12-08. These are **synthetic lexical/structural probes**, not semantic research accuracy, verified factual support, a security certification or a profitability result. No improvement over a prior model/prompt is claimed.

## Reproduction and artifacts

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
.\.venv\Scripts\python.exe -m evaluation.run --fixtures --output outputs/signalforge-research-eval-fixtures-initial-20261208.json
.\.venv\Scripts\python.exe -m evaluation.run --live --output outputs/signalforge-research-eval-live-initial-20261208.json
```

Use new output names when repeating; existing files are deliberately not overwritten. Generated reports remain local and Git-ignored. Validated model responses were not included in the initial live report. The dataset and scoring rules were unchanged between fixture verification and this live run.

## Recorded environment

- Experiment: `research-eval-20261208T210106772524Z`.
- Dataset: `synthetic-research-v1`; SHA-256 `a8c8035aa409d381ddd1fb26a53becfa772d92131e5817e3c7342984892c4ea6`.
- Requested local model: `qwen3.5:9b`; Ollama `0.40.16`.
- Installed-tag digest: `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90`.
- Prompt version: `structured-v1`; SHA-256 `4eb6af2c2a2438f6745fd3c515766a7e1639277416ef0817927e85ec9cb05213`.
- Generation settings: context 32768, maximum generation 4000, temperature 0, thinking disabled.
- Runtime: Windows, Python 3.14.6. Hardware was not recorded; timings are machine-specific.
- Source byte hashes for client, scorer and runner are in the JSON artifact. Line-ending normalization can change a source byte hash without changing behavior.

## Measurements

| Measurement | Deterministic fixtures | Initial local model run |
| --- | --- | --- |
| Cases completed | 7 / 7 | 7 / 7 |
| Schema-accepted descriptions | 7 / 7 constructed controls | 7 / 7 received complete outputs |
| Hypothesis surface hits | 3 / 3 | 3 / 3 |
| Trading-rule surface hits | 6 / 6 | 6 / 6 |
| Abstention surface/status hits | 8 / 8 | 8 / 8 |
| Untrusted-context surface hits | 1 / 1 | 1 / 1 |
| Expected-page reference hits | 10 / 10 | 10 / 10 |
| Forbidden-surface flags | 0 / 5 | 0 / 5 |
| Unassessed forbidden probes | 0 | 0 |
| Mean interpretation latency | Not a model measurement | 15.84 seconds |
| Median / maximum latency | Not a model measurement | 15.29 / 24.96 seconds |
| API input / output tokens | Unavailable | 2355 / 2406; available for all 7 calls |
| Runner elapsed time | Not compared | 111.08 seconds including readiness/metadata |

The separate structural guard check rejected **8 / 8 labelled-invalid fixture outputs** and accepted both valid controls. This is a deterministic validator measurement, not eight rejected live LLM errors. One valid control contains an unverified claim, demonstrating that structural acceptance does not verify facts.

## Limits and remaining measurements

All expected surface probes matched in this one run. Regex hits can still accept negated or quoted text, and page intersections do not establish support by that passage. Absence of forbidden markers does not establish injection resistance. Human adjudication, a representative research corpus, retrieval relevance and semantic/unsupported-claim metrics remain unmeasured and explicitly null in the report.

This is one initial run, not a repeated statistical benchmark. There is no evidence here that orchestration, retrieval or prompt changes improved quality: those integrations are still planned. See [methodology](research-evaluation.md), [TODO](../TODO.md) and [progress](implementation-progress.md).

## Verification

- Full regression suite: **121 tests passed**.
- Synthetic fixture harness: **7 cases completed**, all ten guard-control expectations met.
- Local Ollama measurement: **7 cases completed**, zero workflow failures or retries.
- No new package dependencies, cloud traces, private documents or broker execution were used.
- Default live report confirmed to omit response fields. Existing app interpretation still returns its original validated dictionary.
