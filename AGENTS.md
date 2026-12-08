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

## Development workflow

Unless the user explicitly directs otherwise:

- Inspect the existing implementation before changing it, avoid duplicating
  functionality, and relate the work to the platform's overall purpose.
- Use the local Ollama helper for suitable low-risk routine work when useful,
  with only synthetic, non-sensitive input. Never give it broker credentials,
  account information or live execution controls. Independently review its
  output. Keep AI research interpretation separate from deterministic strategy,
  risk and trading systems.
- Use available project agents when their specialization is relevant. The
  Reviewer / project progress reviewer checks direction and independently
  reviews significant changes. Check usage with the credit monitor when
  accessible; use review starter when useful. Mapping handles rule-to-setting
  work; parameter split handles period and parameter testing; Blueprint covers
  constrained specifications and integrity; Simulation covers datasets and
  simulations; strategy preflight covers configuration and paper-claim checks;
  platform progress and platform feature cover broader direction and features
  when available. Continue with appropriate alternatives if an agent is
  unavailable.
- Before finishing a meaningful feature, run relevant tests, review changed
  files, check regressions and secrets, obtain independent review for significant
  changes, and update documentation when behavior changes.
- The owner intentionally made the repository public. Keep that visibility;
  never change it automatically. Review staged files for private information
  before each push. Commit descriptively and push completed, tested milestones
  to `origin/main`; do not push incomplete or failing work. Stage only reviewed
  task-related changes and preserve unrelated user work. Never commit
  credentials, `.env`, local models, private data or machine-specific generated
  files.
- At the end of a substantial task, report what changed, agents used, tests,
  unresolved issues, the commit message and whether the push succeeded.
