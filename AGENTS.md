# Project boundaries

- Never change shared ChatGPT or Codex configuration, authentication, model
  selection, provider endpoints, or global proxy settings to use Ollama.
- Connect to Ollama through the application's explicit local endpoint only.
- Do not enable live trading. Paper-account requests must use the fixed Alpaca
  paper endpoint; a connection check does not approve or submit orders.
