import { useState, type FormEvent } from 'react'
import { ArrowUpRight, ChartCandlestick, Info } from 'lucide-react'

function validSymbol(value: string) {
  return /^[A-Z0-9._-]+(?::[A-Z0-9._-]+)?$/.test(value) && value.length <= 40
}

function widgetUrl(symbol: string, theme: 'dark' | 'light') {
  // Use the hosted iframe itself so no TradingView script runs in SignalForge's origin.
  const settings = JSON.stringify({
    autosize: true, symbol, interval: 'D', timezone: 'Etc/UTC', theme,
    style: '1', locale: 'en', allow_symbol_change: true,
    withdateranges: true, hide_volume: false, width: '100%', height: '100%',
    support_host: 'https://www.tradingview.com',
  })
  return `https://www.tradingview-widget.com/embed-widget/advanced-chart/?locale=en#${encodeURIComponent(settings)}`
}

export function TradingViewChart({ symbol, onSymbolChange, theme }: {
  symbol: string; onSymbolChange: (value: string) => void; theme: 'dark' | 'light'
}) {
  const [draft, setDraft] = useState(symbol)
  const [error, setError] = useState('')

  function applySymbol(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const next = draft.trim().toUpperCase()
    if (!validSymbol(next)) {
      setError('Enter a ticker such as NASDAQ:QQQ or NYSE:SPY.')
      return
    }
    setError('')
    onSymbolChange(next)
  }

  return (
    <section className="panel glow flex min-h-[570px] flex-col overflow-hidden rounded-2xl">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b hairline px-5 py-4">
        <div className="flex items-center gap-3">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl" style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}><ChartCandlestick size={18} strokeWidth={1.8} /></span>
          <div><div className="text-sm font-semibold">Market chart</div><div className="muted mt-0.5 text-[11px]">TradingView · external market context</div></div>
        </div>
        <form onSubmit={applySymbol} className="flex items-center gap-2">
          <label className="sr-only" htmlFor="market-symbol">TradingView symbol</label>
          <input id="market-symbol" value={draft} onChange={event => setDraft(event.target.value)} maxLength={40} spellCheck={false} className="input w-36 rounded-lg px-2.5 py-2 text-xs uppercase sm:w-40" />
          <button type="submit" className="soft-button rounded-lg px-3 py-2 text-xs font-medium">Show</button>
        </form>
      </div>
      {error && <div role="alert" className="border-b hairline px-5 py-2 text-xs text-rose-400">{error}</div>}
      <iframe
        key={`${symbol}-${theme}`}
        title={`TradingView chart, initially ${symbol}`}
        src={widgetUrl(symbol, theme)}
        sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox"
        referrerPolicy="no-referrer"
        className="w-full min-h-[480px] flex-1 border-0"
      />
      <div className="border-t hairline py-1 text-center text-[11px] muted"><a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer" className="hover:underline">Chart by TradingView</a></div>
      <div className="border-t hairline px-5 py-3 text-[11px] leading-5 muted">
        <span className="flex items-start gap-2"><Info size={13} className="mt-0.5 shrink-0" />
          <span>This isolated chart contacts TradingView. Browser network details may be shared; SignalForge does not pass PDFs, CSVs or backtest results to it. Starts at {symbol} · 1-day interval · UTC. Exchange coverage and delay vary. Symbol changes inside the widget do not change SignalForge rules or results. No simulated fills are shown here. If the embed is blank, use the direct link below.</span>
        </span>
        <a className="accent mt-2 inline-flex items-center gap-1 hover:underline" href={`https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbol)}`} target="_blank" rel="noopener noreferrer">Open {symbol} on TradingView <ArrowUpRight size={12} /></a>
      </div>
    </section>
  )
}
