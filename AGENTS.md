# Project boundaries

- Never change shared ChatGPT or Codex configuration, authentication, model
  selection, provider endpoints, or global proxy settings to use Ollama.
- Connect to Ollama through the application's explicit local endpoint only.
- Do not enable live trading. Paper-account requests must use the fixed Alpaca
  paper endpoint; a connection check does not approve or submit orders.

## Optional local development helper

- `python -m tools.ollama_dev` uses a separate local Ollama client for small,
  non-sensitive tasks. Supply explicit synthetic content only; never pass
  `.env` contents, secrets, account data or private papers. Its marker filter
  cannot detect every secret. Do not automatically load repository context.
- Codex retains architecture, financial and strategy correctness, backtesting,
  broker integration, risk controls, security and final review. Review and
  validate suggestions before using them. Never execute model output directly.
