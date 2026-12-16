import { useEffect, useMemo, useRef, useState } from 'react'
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries,
  createChart, createSeriesMarkers, type IChartApi, type Time,
} from 'lightweight-charts'
import { Activity, ArrowUpRight, ChartCandlestick, Info } from 'lucide-react'

export type Bar = {
  time: string; open: number; high: number; low: number; close: number;
  volume: number; segment: 'historical' | 'later'
}
export type FillMarker = { time: string; side: 'buy' | 'sell'; segment: string }
export type ChartPayload = {
  bars: Bar[]; markers: FillMarker[]; source: string; source_type: string;
  interval: string; timezone: string; chart_subset: boolean;
  later?: { symbol: string } | null
}

function demoBars(): Bar[] {
  const bars: Bar[] = []
  let previous = 186
  for (let i = 0; i < 90; i++) {
    const date = new Date(Date.UTC(2025, 0, 2 + i))
    if (date.getUTCDay() === 0 || date.getUTCDay() === 6) continue
    const drift = Math.sin(i * .47) * 2.8 + Math.cos(i * .13) * 2.1 + .27
    const close = Math.max(35, previous + drift)
    const open = previous + Math.sin(i * 1.9) * .8
    bars.push({
      time: date.toISOString().slice(0, 10),
      open, close, high: Math.max(open, close) + 1.1 + (i % 3) * .3,
      low: Math.min(open, close) - 1.2 - (i % 4) * .2,
      volume: 700000 + (i * 7919) % 900000,
      segment: 'historical',
    })
    previous = close
  }
  return bars
}

export function MarketChart({ data, preview, theme, onPreview }: {
  data: ChartPayload | null; preview: boolean; theme: 'dark' | 'light'; onPreview: () => void
}) {
  const container = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const [hover, setHover] = useState<Bar | null>(null)
  const [boundary, setBoundary] = useState<number | null>(null)
  const [range, setRange] = useState('All')
  const bars = useMemo(() => data?.bars?.length ? data.bars : preview ? demoBars() : [], [data, preview])
  const isDark = theme === 'dark'
  const laterStart = bars.find(bar => bar.segment === 'later')?.time

  useEffect(() => {
    if (!container.current || !bars.length) return
    const chart = createChart(container.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: isDark ? '#10131b' : '#ffffff' },
        textColor: isDark ? '#8791a3' : '#738096',
        fontFamily: 'Inter, ui-sans-serif, system-ui',
        fontSize: 11,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: isDark ? '#222833' : '#edf0f4' },
        horzLines: { color: isDark ? '#222833' : '#edf0f4' },
      },
      rightPriceScale: { borderColor: isDark ? '#303644' : '#e6e9ef' },
      timeScale: { borderColor: isDark ? '#303644' : '#e6e9ef', timeVisible: false, rightOffset: 5 },
      crosshair: { mode: CrosshairMode.Normal },
    })
    chartRef.current = chart
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: '#3dc8aa', downColor: '#f46a7b',
      borderUpColor: '#3dc8aa', borderDownColor: '#f46a7b',
      wickUpColor: '#3dc8aa', wickDownColor: '#f46a7b',
      priceFormat: { type: 'price', precision: 2, minMove: .01 },
    })
    candles.priceScale().applyOptions({ scaleMargins: { top: .08, bottom: .25 } })
    candles.setData(bars.map(({ time, open, high, low, close }) => ({
      time: time as Time, open, high, low, close,
    })))
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: '',
      priceFormat: { type: 'volume' },
      lastValueVisible: false,
      priceLineVisible: false,
    })
    volume.priceScale().applyOptions({ scaleMargins: { top: .8, bottom: 0 } })
    volume.setData(bars.map(({ time, volume, open, close }) => ({
      time: time as Time, value: volume,
      color: close >= open ? '#3dc8aa55' : '#f46a7b55',
    })))
    if (data?.markers?.length) {
      const times = new Set(bars.map(bar => bar.time))
      createSeriesMarkers(candles, data.markers.filter(marker => times.has(marker.time)).map(marker => ({
        time: marker.time as Time,
        position: marker.side === 'buy' ? 'belowBar' as const : 'aboveBar' as const,
        color: marker.side === 'buy' ? '#3dc8aa' : '#f46a7b',
        shape: marker.side === 'buy' ? 'arrowUp' as const : 'arrowDown' as const,
        text: marker.side === 'buy' ? 'Sim buy' : 'Sim sell',
      })))
    }
    const updateBoundary = () => {
      const coordinate = laterStart ? chart.timeScale().timeToCoordinate(laterStart as Time) : null
      setBoundary(coordinate == null ? null : coordinate)
    }
    chart.subscribeCrosshairMove(event => {
      const candle = event.seriesData.get(candles)
      if (!event.time || !candle || !('open' in candle)) { setHover(null); return }
      setHover(bars.find(bar => bar.time === event.time) || null)
    })
    chart.timeScale().fitContent()
    chart.timeScale().subscribeVisibleLogicalRangeChange(updateBoundary)
    const resize = new ResizeObserver(updateBoundary)
    resize.observe(container.current)
    requestAnimationFrame(updateBoundary)
    return () => { resize.disconnect(); chartRef.current = null; chart.remove() }
  }, [bars, data, isDark, laterStart])

  function changeRange(label: string, count?: number) {
    if (!chartRef.current || !bars.length) return
    setRange(label)
    if (!count) chartRef.current.timeScale().fitContent()
    else chartRef.current.timeScale().setVisibleLogicalRange({
      from: Math.max(0, bars.length - count), to: bars.length - 1,
    })
  }

  const symbol = data?.later?.symbol || (data ? 'Symbol unverified' : preview ? 'DEMO' : 'No instrument')
  const first = bars[0]?.time
  const last = bars[bars.length - 1]?.time

  return (
    <section className="panel glow flex min-h-[480px] flex-col overflow-hidden rounded-2xl">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b hairline px-5 py-4">
        <div className="flex items-center gap-3">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl" style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}>
            <ChartCandlestick size={18} strokeWidth={1.8} />
          </span>
          <div>
            <div className="flex items-center gap-2 text-sm font-semibold">{symbol}<span className="soft font-normal">/ Daily</span></div>
            <div className="muted mt-0.5 text-[11px]">{data ? 'Saved historical bars' : preview ? 'Synthetic visual preview' : 'Chart workspace'}</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="pill rounded-lg px-2.5 py-1.5 text-xs muted">1D</span>
          <span className="pill rounded-lg px-2.5 py-1.5 text-xs muted">{data ? 'Historical' : preview ? 'Demo' : 'No data'}</span>
        </div>
      </div>
      {bars.length ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b hairline px-5 py-2 text-[10px] muted">
            <div className="tabular-nums">{hover ? `${hover.time} · O ${hover.open.toFixed(2)}  H ${hover.high.toFixed(2)}  L ${hover.low.toFixed(2)}  C ${hover.close.toFixed(2)}  Vol ${hover.volume.toLocaleString()} · ${hover.segment}` : 'Hover over a candle for OHLC and volume'}</div>
            <div className="flex gap-1" aria-label="Chart date range">{([['1M', 22], ['3M', 66], ['1Y', 252], ['All', 0]] as const).map(([label, count]) => <button key={label} onClick={() => changeRange(label, count)} aria-pressed={range === label} className={`rounded px-2 py-1 ${range === label ? 'accent' : 'soft-button'}`}>{label}</button>)}</div>
          </div>
          <div className="relative min-h-[330px] flex-1 px-1 pb-1 pt-4">
            <div className="absolute inset-0" ref={container} aria-label={preview ? 'Synthetic sample price chart' : 'Saved historical price chart'} />
            {laterStart && boundary != null && <div className="pointer-events-none absolute inset-y-0 z-10 border-l-2 border-dashed border-[#8d85ff]" style={{ left: `${boundary}px` }}><span className="absolute left-2 top-4 whitespace-nowrap rounded bg-[#28253e] px-2 py-1 text-[10px] font-semibold text-[#c8c3ff]">Later data · {laterStart}</span></div>}
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t hairline px-5 py-3 text-[11px] muted">
            <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-[#3dc8aa]" /> Rising</span>
            <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-[#f46a7b]" /> Falling</span>
            {laterStart && <span className="flex items-center gap-1.5 accent"><span className="h-2 w-2 rounded-full bg-[#8d85ff]" /> Later period starts {laterStart}</span>}
            <span className="ml-auto">{first} — {last}</span>
          </div>
        </>
      ) : (
        <div className="relative flex min-h-[330px] flex-1 flex-col items-center justify-center overflow-hidden px-8 text-center">
          <div className="subtle-grid absolute inset-0" />
          <div className="relative flex h-14 w-14 items-center justify-center rounded-2xl" style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}><Activity size={23} strokeWidth={1.5} /></div>
          <h3 className="relative mt-5 text-[15px] font-semibold">Your chart starts with real saved data</h3>
          <p className="relative muted mt-2 max-w-xs text-sm leading-6">Open a checked backtest to see its price history, volume and simulated fills.</p>
          <button onClick={onPreview} className="soft-button relative mt-6 flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium"><ArrowUpRight size={14} /> Preview chart design</button>
        </div>
      )}
      <div className="border-t hairline px-5 py-3 text-[11px] leading-5 muted">
        <span className="flex items-start gap-2"><Info size={13} className="mt-0.5 shrink-0" />
          <span>{data ? `${data.source_type} · ${data.source} · ${data.interval} · Timezone: ${data.timezone}${data.chart_subset ? ' · Chart shows the latest 1,200 bars per period' : ''}. No live quotes.` :
            preview ? 'Synthetic sample solely to preview the interface. It is not market data or a backtest.' :
            'No market data loaded. This chart never sends orders.'}</span>
        </span>
      </div>
    </section>
  )
}
