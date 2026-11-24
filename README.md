# SignalForge — AI-Assisted Quant Research Platform

Open **Start SignalForge.cmd**. The app uses the local Ollama
`qwen3.5:9b` model; it never changes Codex settings.

1. Choose a text-based PDF and read it with Ollama.
2. Ask Ollama for rules, review the proposal against the paper, choose a daily
   CSV and run a historical backtest. Save the result if you want to keep it.
3. Open a saved result to recheck its inputs and reproduce the simulation.
4. Enter paper credentials and select **Preview saved strategy**. Specify the
   symbol, quantity, limits and today's starting equity. The preview uses
   completed IEX daily bars and read-only paper account information.

The preview sends no orders and does not enforce risk limits. The symbol and
starting-equity baseline are user-supplied and unverified. IEX is one exchange,
not the consolidated market; the last close is not a live executable quote.
Credentials are not saved. The backtest supports only daily long/flat rules with
closing prices, simple moving averages and explicit comparisons. Missing
market sessions and corporate actions in the historical CSV are not verified.
Historical fills and costs are simulated and do not establish profitability.

Automated paper trading is not yet operational: it needs durable order
reconciliation, enforced risk limits, stop/restart handling and explicit
activation. The paper-only transport is not connected to the app. Live trading
is not enabled.
