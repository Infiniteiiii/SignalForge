import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import {
  Activity, ArrowRight, BookOpen, Check, ChevronRight, CircleAlert,
  Database, FileText, FolderOpen, Info, Layers3, LockKeyhole,
  Moon, PanelLeftClose, Plus, ShieldCheck, Sparkles, Sun, UploadCloud, X,
} from 'lucide-react'
import { MarketChart, type ChartPayload } from './MarketChart'
import { TradingViewChart } from './TradingViewChart'

type Stage = 'paper' | 'strategy' | 'results' | 'paper-trading'
type Claim = { topic: string; status: 'paper_claim' | 'inference' | 'unknown'; statement: string; pages: number[] }
type Spec = { title: string | null; claims: Claim[] }
type Paper = { id: string; name: string; pages: number; spec: Spec | null }
type Proposal = { supported: boolean; rules: Record<string, unknown> | null; missing: string[] }
type DataFile = { rows: number; start: string; end: string }
type Run = ChartPayload & {
  paper: string; period: [string, string]; return_percent: string;
  net_profit: string; drawdown_percent: string; fills: number; fees: string;
  ending_shares: number; benchmark: string | null; notice: string;
  later: null | {
    symbol: string; period: [string, string]; return_percent: string;
    net_profit: string; drawdown_percent: string; fills: number;
    conditions_met: boolean; checks: Record<string, boolean>; prior_exposure: string
  }
}
const STAGES: { id: Stage; title: string; subtitle: string; icon: typeof FileText }[] = [
  { id: 'paper', title: 'Research paper', subtitle: 'Start with a source', icon: FileText },
  { id: 'strategy', title: 'Strategy review', subtitle: 'Interpret and inspect', icon: Sparkles },
  { id: 'results', title: 'Backtest results', subtitle: 'Check the evidence', icon: Activity },
  { id: 'paper-trading', title: 'Paper trading', subtitle: 'Supervised only', icon: ShieldCheck },
]

async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, { ...options, cache: 'no-store' })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || 'The local request failed.')
  return data as T
}

function formatNumber(value: string | null | undefined, suffix = '') {
  return value == null ? 'Unavailable' : value + suffix
}

function ruleOverview(rules: Record<string, unknown>): { label: string; text: string; topic: string }[] {
  const rows: { label: string; text: string; topic: string }[] = []
  if (Array.isArray(rules.features)) for (const item of rules.features) {
    if (!item || typeof item !== 'object') continue
    const feature = item as Record<string, unknown>
    rows.push({ label: `Feature: ${String(feature.id ?? '?')}`,
      text: feature.kind === 'sma' ? `${String(feature.window)}-day simple moving average of close` : 'Daily closing price', topic: 'signal' })
  }
  for (const topic of ['entry', 'exit']) {
    const group = rules[topic]
    if (!group || typeof group !== 'object') continue
    const conditions = (group as Record<string, unknown>).conditions
    if (!Array.isArray(conditions)) continue
    conditions.forEach((item, index) => {
      if (!item || typeof item !== 'object') return
      const condition = item as Record<string, unknown>
      const right = condition.right
      const target = right && typeof right === 'object' ?
        String((right as Record<string, unknown>).value ?? '?') : String(right ?? '?')
      rows.push({ label: `${topic === 'entry' ? 'Entry' : 'Exit'} ${index + 1}`,
        text: `${String(condition.left ?? '?')} ${String(condition.operator ?? '?')} ${target}`, topic })
    })
  }
  return rows
}

function StatusDot({ on }: { on: boolean }) {
  return <span className={`h-1.5 w-1.5 rounded-full ${on ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]' : 'bg-amber-400'}`} />
}

function App() {
  const [stage, setStage] = useState<Stage>('paper')
  const [theme, setTheme] = useState<'dark' | 'light'>(() => localStorage.getItem('signalforge-theme') === 'light' ? 'light' : 'dark')
  const [chartView, setChartView] = useState<'market' | 'saved'>('market')
  const [marketSymbol, setMarketSymbol] = useState('NASDAQ:QQQ')
  const [sidebar, setSidebar] = useState(true)
  const [connected, setConnected] = useState(false)
  const [paper, setPaper] = useState<Paper | null>(null)
  const [proposal, setProposal] = useState<Proposal | null>(null)
  const [dataFile, setDataFile] = useState<DataFile | null>(null)
  const [reviewNotes, setReviewNotes] = useState('')
  const [mappingNotes, setMappingNotes] = useState('')
  const [reviewConfirmed, setReviewConfirmed] = useState(false)
  const [unknownsReviewed, setUnknownsReviewed] = useState(false)
  const [mappingConfirmed, setMappingConfirmed] = useState(false)
  const [mappingUnknownsReviewed, setMappingUnknownsReviewed] = useState(false)
  const [rulesText, setRulesText] = useState('')
  const [startingCash, setStartingCash] = useState('25000')
  const [feeBps, setFeeBps] = useState('5')
  const [slippageBps, setSlippageBps] = useState('5')
  const [laterFile, setLaterFile] = useState<DataFile | null>(null)
  const [symbol, setSymbol] = useState('')
  const [minBars, setMinBars] = useState('60')
  const [minRoundtrips, setMinRoundtrips] = useState('5')
  const [maxDrawdown, setMaxDrawdown] = useState('20')
  const [planFrozen, setPlanFrozen] = useState(false)
  const [sameSource, setSameSource] = useState(false)
  const [priorExposure, setPriorExposure] = useState('unknown')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState(false)
  const [runs, setRuns] = useState<string[]>([])
  const [run, setRun] = useState<Run | null>(null)
  const [runName, setRunName] = useState('')
  const [dragging, setDragging] = useState(false)
  const busyRef = useRef(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const csvInput = useRef<HTMLInputElement>(null)
  const laterInput = useRef<HTMLInputElement>(null)
  const themeButton = useRef<HTMLButtonElement>(null)
  const themeTransitioning = useRef(false)

  useEffect(() => { localStorage.setItem('signalforge-theme', theme) }, [theme])

  async function toggleTheme() {
    if (themeTransitioning.current) return
    const next = theme === 'dark' ? 'light' : 'dark'
    const button = themeButton.current
    if (!button || !document.startViewTransition || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setTheme(next)
      return
    }
    themeTransitioning.current = true
    const rect = button.getBoundingClientRect()
    const x = rect.left + rect.width / 2
    const y = rect.top + rect.height / 2
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))
    try {
      const transition = document.startViewTransition(() => flushSync(() => setTheme(next)))
      await transition.ready
      await document.documentElement.animate(
        { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
        { duration: 680, easing: 'cubic-bezier(.22, 1, .36, 1)', pseudoElement: '::view-transition-new(root)' },
      ).finished
      await transition.finished
    } catch {
      setTheme(next)
    } finally {
      themeTransitioning.current = false
    }
  }
  useEffect(() => {
    api<{ name: string }>('/api/status').then(() => setConnected(true)).catch(() => setConnected(false))
    api<{ runs: string[] }>('/api/runs').then(value => setRuns(value.runs)).catch(() => {})
    const remembered = localStorage.getItem('signalforge-paper-id')
    if (remembered && /^[0-9a-f]{32}$/.test(remembered)) {
      api<Paper & { proposal?: Proposal; data?: DataFile }>(`/api/papers/${remembered}`)
        .then(value => {
          setPaper(value); setProposal(value.proposal || null); setDataFile(value.data || null)
          setRulesText(value.proposal?.rules ? JSON.stringify(value.proposal.rules, null, 2) : '')
        }).catch(() => localStorage.removeItem('signalforge-paper-id'))
    }
  }, [])

  async function upload(file?: File) {
    if (!file || busyRef.current) return
    if (!file.name.toLowerCase().endsWith('.pdf') || file.size > 15_000_000) {
      setError('Choose a PDF smaller than 15 MB.')
      return
    }
    busyRef.current = true; setBusy(true); setError('')
    try {
      const next = await api<Paper>('/api/papers', {
        method: 'POST', headers: { 'Content-Type': 'application/pdf', 'X-File-Name': file.name }, body: file,
      })
      setPaper(next); setProposal(null); setDataFile(null); setRun(null); setRunName('')
      setLaterFile(null); setPlanFrozen(false); setSymbol(''); setPreview(false); setChartView('market'); setStage('paper')
      localStorage.setItem('signalforge-paper-id', next.id)
      setReviewNotes(''); setMappingNotes(''); setReviewConfirmed(false); setUnknownsReviewed(false)
      setMappingConfirmed(false); setMappingUnknownsReviewed(false); setRulesText('')
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Could not import the PDF.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function interpret() {
    if (!paper || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const result = await api<{ spec: Spec }>(`/api/papers/${paper.id}/interpret`, { method: 'POST' })
      setPaper({ ...paper, spec: result.spec }); setStage('strategy')
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Local interpretation failed.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function openRun(name: string) {
    if (busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const [result, planState] = await Promise.all([
        api<Run>(`/api/runs/${encodeURIComponent(name)}`),
        api<{ plan: null | { symbol: string; criteria: { min_eligible_bars: number; min_roundtrips: number; max_drawdown_percent: string } }; later: DataFile | null }>(`/api/runs/${encodeURIComponent(name)}/plan`),
      ])
      setRun(result); setRunName(name); setPreview(false); setStage('results')
      setChartView('saved')
      setPlanFrozen(Boolean(planState.plan)); setLaterFile(planState.later); setSameSource(false)
      if (planState.plan) {
        setSymbol(planState.plan.symbol)
        setMarketSymbol(planState.plan.symbol)
        setMinBars(String(planState.plan.criteria.min_eligible_bars))
        setMinRoundtrips(String(planState.plan.criteria.min_roundtrips))
        setMaxDrawdown(planState.plan.criteria.max_drawdown_percent)
      } else setSymbol('')
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Could not open the checked result.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function propose() {
    if (!paper || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const result = await api<{ proposal: Proposal }>(`/api/papers/${paper.id}/propose`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ notes: reviewNotes, confirmed: reviewConfirmed, unknowns_reviewed: unknownsReviewed }),
      })
      setProposal(result.proposal)
      setRulesText(result.proposal.rules ? JSON.stringify(result.proposal.rules, null, 2) : '')
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Could not create a proposal.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function uploadCsv(file?: File) {
    if (!paper || !file || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const result = await api<DataFile>(`/api/papers/${paper.id}/data`, {
        method: 'POST', headers: { 'Content-Type': 'text/csv' }, body: file,
      })
      setDataFile(result)
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Could not read the daily CSV.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function backtest() {
    if (!paper || !proposal?.supported || !dataFile || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const rules = JSON.parse(rulesText)
      const result = await api<{ run_name: string; result: Run }>(`/api/papers/${paper.id}/backtest`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          rules, notes: mappingNotes, confirmed: mappingConfirmed, unknowns_reviewed: mappingUnknownsReviewed,
          starting_cash: startingCash, fee_bps: Number(feeBps), slippage_bps: Number(slippageBps),
        }),
      })
      setRun(result.result); setRunName(result.run_name); setRuns(previous => [result.run_name, ...previous]); setPreview(false); setStage('results')
      setChartView('saved')
      setLaterFile(null); setSameSource(false); setPlanFrozen(false)
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'The reviewed backtest could not run.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function freezePlan() {
    if (!runName || !symbol.trim() || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      await api(`/api/runs/${encodeURIComponent(runName)}/plan`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol: symbol.trim().toUpperCase(), min_bars: Number(minBars),
          min_roundtrips: Number(minRoundtrips), max_drawdown: maxDrawdown,
        }),
      })
      setPlanFrozen(true)
      setMarketSymbol(symbol.trim().toUpperCase())
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Could not freeze criteria.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function uploadLaterCsv(file?: File) {
    if (!runName || !file || !planFrozen || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const result = await api<DataFile>(`/api/runs/${encodeURIComponent(runName)}/later-data`, {
        method: 'POST', headers: { 'Content-Type': 'text/csv' }, body: file,
      })
      setLaterFile(result)
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Could not read later data.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  async function validateLater() {
    if (!runName || !laterFile || !sameSource || busyRef.current) return
    busyRef.current = true; setBusy(true); setError('')
    try {
      const result = await api<{ result: Run }>(`/api/runs/${encodeURIComponent(runName)}/validate`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ same_instrument_source: sameSource, prior_exposure: priorExposure }),
      })
      setRun(result.result)
    } catch (exc) { setError(exc instanceof Error ? exc.message : 'Later-data validation could not run.') }
    finally { busyRef.current = false; setBusy(false) }
  }

  const selectedIndex = STAGES.findIndex(item => item.id === stage)
  const stageInfo = STAGES[selectedIndex]
  const completed = [Boolean(paper?.spec), Boolean(proposal?.supported && run), Boolean(run?.later), false]
  let displayedRules: ReturnType<typeof ruleOverview> = []
  try { if (rulesText) displayedRules = ruleOverview(JSON.parse(rulesText)) } catch { /* exact JSON remains editable below */ }

  return (
    <div className={`app ${theme} flex overflow-hidden`}>
      <div className="ambient fixed inset-0" aria-hidden="true" />
      {sidebar && <aside className="panel relative z-20 hidden min-h-screen w-[244px] shrink-0 flex-col border-y-0 border-l-0 lg:flex">
        <div className="flex h-[76px] items-center gap-3 border-b hairline px-5">
          <div className="relative flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[#a29bff] to-[#5a53cf] text-white shadow-[0_5px_18px_#746cff55]">
            <Activity size={18} strokeWidth={2.2} />
          </div>
          <div className="leading-tight"><div className="text-[15px] font-semibold tracking-[-.03em]">SignalForge</div><div className="soft mt-0.5 text-[10px] tracking-[.08em] uppercase">Research workspace</div></div>
        </div>
        <div className="scrollbar flex-1 overflow-y-auto px-3 py-6">
          <div className="soft px-3 text-[10px] font-semibold tracking-[.15em] uppercase">Workflow</div>
          <nav className="mt-3 space-y-1" aria-label="Workflow stages">
            {STAGES.map((item, index) => {
              const Icon = item.icon
              return <button key={item.id} onClick={() => setStage(item.id)} className={`nav-item ${stage === item.id ? 'active' : ''} flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left`}>
                <Icon size={17} strokeWidth={1.7} />
                <span className="min-w-0 flex-1"><span className="block text-[13px] font-medium">{item.title}</span><span className="mt-0.5 block text-[10px] opacity-70">{item.subtitle}</span></span>
                {completed[index] ? <Check size={14} /> : <span className="text-[11px] opacity-50">0{index + 1}</span>}
              </button>
            })}
          </nav>
          <div className="my-7 border-t hairline" />
          <div className="soft px-3 text-[10px] font-semibold tracking-[.15em] uppercase">Workspace</div>
          <button onClick={() => setStage('results')} className="nav-item mt-3 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-[13px]"><Database size={16} /> Saved results <span className="ml-auto text-xs">{runs.length}</span></button>
          <button disabled={busy} onClick={() => fileInput.current?.click()} className="nav-item mt-1 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-[13px]"><Plus size={16} /> New research</button>
        </div>
        <div className="border-t hairline p-4"><div className="flex items-center gap-2 text-[11px] muted"><StatusDot on={connected} /> {connected ? 'Local Python service ready' : 'Local Python service offline'}</div></div>
      </aside>}

      <main className="relative z-10 min-w-0 flex-1">
        <header className="flex h-[76px] items-center justify-between border-b hairline px-5 md:px-8">
          <div className="flex items-center gap-4">
            <button onClick={() => setSidebar(!sidebar)} className="soft-button hidden rounded-lg p-2 lg:block" aria-label="Toggle sidebar"><PanelLeftClose size={16} /></button>
            <div className="soft hidden items-center gap-2 text-[12px] sm:flex"><span>Workspace</span><ChevronRight size={13} /><span style={{ color: 'var(--text)' }}>{stageInfo.title}</span></div>
            <div className="text-sm font-semibold lg:hidden">SignalForge</div>
          </div>
          <div className="flex items-center gap-2">
            <span className="pill hidden items-center gap-2 rounded-full px-3 py-1.5 text-[11px] muted sm:flex"><StatusDot on={connected} /> {connected ? 'Local' : 'Offline'}</span>
            <button ref={themeButton} onClick={toggleTheme} className="soft-button rounded-lg p-2.5" aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}>{theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}</button>
          </div>
        </header>

        <div className="scrollbar mx-auto max-w-[1580px] overflow-y-auto px-5 pb-12 pt-7 md:px-8 md:pt-9">
          <div className="fade-in mb-7 flex flex-wrap items-end justify-between gap-4" key={stage}>
            <div>
              <div className="accent flex items-center gap-2 text-[11px] font-semibold tracking-[.16em] uppercase"><Layers3 size={13} /> Stage 0{selectedIndex + 1} / 04</div>
              <h1 className="mt-3 text-[29px] font-semibold tracking-[-.045em] md:text-[36px]">{stageInfo.title}</h1>
              <p className="muted mt-2 max-w-2xl text-[13px] leading-6">
                {stage === 'paper' && 'Turn a research paper into an inspectable, source-aware description.'}
                {stage === 'strategy' && 'Compare the local AI interpretation with the original paper before testing.'}
                {stage === 'results' && 'Read historical performance and later-data checks without losing the limitations.'}
                {stage === 'paper-trading' && 'Paper execution is a separate supervised step with explicit limits and approval.'}
              </p>
            </div>
            <span className="pill flex items-center gap-2 rounded-full px-3 py-2 text-[11px] muted"><LockKeyhole size={12} /> Local research workspace</span>
          </div>

          <div className="mb-6 flex gap-2 overflow-x-auto pb-1 lg:hidden">
            {STAGES.map((item, index) => <button key={item.id} onClick={() => setStage(item.id)} className={`pill shrink-0 rounded-lg px-3 py-2 text-xs ${stage === item.id ? 'accent' : 'muted'}`}>0{index + 1} {item.title}</button>)}
          </div>

          {error && <div role="alert" className="mb-6 flex items-start gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-300"><CircleAlert size={17} className="mt-0.5 shrink-0" /><span className="flex-1">{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={15} /></button></div>}

          <div className="grid gap-6 xl:grid-cols-[minmax(390px,.82fr)_minmax(500px,1.18fr)]">
            <div className="fade-in min-w-0 space-y-5" key={stage + '-body'}>
              {stage === 'paper' && <>
                <div className="panel glow rounded-2xl p-6">
                  <div className="mb-5 flex items-center justify-between"><div className="flex items-center gap-2 text-[11px] font-semibold tracking-[.13em] uppercase accent"><BookOpen size={14} /> The source</div><span className="soft text-[11px]">Step 01</span></div>
                  <h2 className="text-[19px] font-semibold tracking-tight">{paper ? 'Paper imported' : 'Begin with a paper'}</h2>
                  <p className="muted mt-2 text-[13px] leading-6">{paper ? 'Your PDF stays on this computer. Inspect the source before interpreting its trading idea.' : 'Import an academic or independent research PDF. SignalForge will read its text locally.'}</p>
                  <input ref={fileInput} type="file" accept=".pdf,application/pdf" className="hidden" onChange={event => upload(event.target.files?.[0])} />
                  <button disabled={busy} onClick={() => fileInput.current?.click()} onDragOver={event => { event.preventDefault(); if (!busy) setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={event => { event.preventDefault(); setDragging(false); upload(event.dataTransfer.files[0]) }} className={`drop-area ${dragging ? 'dragging' : ''} mt-6 flex w-full items-center gap-4 rounded-xl p-5 text-left`}>
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl" style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}><UploadCloud size={21} /></span>
                    <span className="min-w-0 flex-1"><strong className="block truncate text-[13px] font-semibold">{paper?.name || 'Choose or drop a PDF'}</strong><span className="muted mt-1 block text-[11px]">{paper ? `${paper.pages} physical pages · text available` : 'Text-based PDF · up to 15 MB'}</span></span><ChevronRight size={16} className="soft" />
                  </button>
                  <div className="mt-6 flex items-center justify-between gap-3">
                    <div className="muted flex items-center gap-2 text-[11px]"><Info size={13} /> No cloud upload</div>
                    <button disabled={!paper || busy || !connected} onClick={interpret} className="primary-button flex items-center gap-2 rounded-lg px-4 py-2.5 text-[12px] font-semibold">{busy ? 'Working locally…' : paper?.spec ? 'Interpret again' : 'Interpret paper'} <ArrowRight size={15} /></button>
                  </div>
                </div>
              </>}

              {stage === 'strategy' && <>
                <div className="panel glow rounded-2xl p-6">
                  <div className="mb-4 flex items-center justify-between"><div className="flex items-center gap-2 text-[11px] font-semibold tracking-[.13em] uppercase accent"><Sparkles size={14} /> Local interpretation</div><span className="pill rounded-full px-2.5 py-1 text-[10px] muted">{paper?.spec ? 'Unverified' : 'Waiting for PDF'}</span></div>
                  <h2 className="text-[19px] font-semibold tracking-tight">{paper?.spec?.title || (paper ? 'Interpretation not run' : 'Add a paper first')}</h2>
                  <p className="muted mt-2 text-[12px] leading-5">{paper?.spec ? `${paper.spec.claims.length} claims generated locally. Check every relevant statement and page against the PDF.` : 'Import and interpret a PDF in the Paper step to begin reviewing its ideas.'}</p>
                  {paper?.spec && <div className="scrollbar mt-5 max-h-[390px] space-y-2 overflow-y-auto pr-1">
                    {paper.spec.claims.map((claim, index) => <div key={index} className="rounded-xl border hairline p-4" style={{ background: 'var(--raised)' }}>
                      <div className="flex flex-wrap items-center gap-2"><span className="text-xs font-semibold">{claim.topic}</span><span className={`rounded-full px-2 py-0.5 text-[10px] ${claim.status === 'unknown' ? 'bg-amber-500/10 text-amber-400' : claim.status === 'inference' ? 'bg-sky-500/10 text-sky-400' : 'bg-violet-500/10 text-violet-400'}`}>{claim.status.replace('_', ' ')}</span><span className="soft ml-auto text-[10px]">{claim.pages.length ? `p. ${claim.pages.join(', ')}` : 'No page cited'}</span></div>
                      <p className="muted mt-2 text-[12px] leading-[1.6]">{claim.statement}</p>
                    </div>)}
                  </div>}
                </div>
                <div className="panel rounded-2xl p-5">
                  <div className="flex items-center gap-2 text-sm font-semibold"><LockKeyhole size={16} className="accent" /> Research review</div>
                  <p className="muted mt-2 text-[12px] leading-6">Compare the claims and unknowns with the original PDF. A proposal is descriptive until you separately review its exact test rules.</p>
                  <label className="mt-4 block text-[11px] font-medium" htmlFor="research-notes">What did you verify? What remains uncertain?</label>
                  <textarea id="research-notes" value={reviewNotes} onChange={event => setReviewNotes(event.target.value)} rows={4} maxLength={8000} placeholder="Write at least 40 characters about the source, assumptions and unknowns…" className="input mt-2 w-full resize-y rounded-xl p-3 text-xs leading-5" />
                  <label className="muted mt-3 flex items-start gap-2 text-[11px] leading-5"><input type="checkbox" checked={reviewConfirmed} onChange={event => setReviewConfirmed(event.target.checked)} className="mt-1 accent-color-violet-500" /> I compared the interpretation with the original PDF for creating a proposal.</label>
                  <label className="muted mt-2 flex items-start gap-2 text-[11px] leading-5"><input type="checkbox" checked={unknownsReviewed} onChange={event => setUnknownsReviewed(event.target.checked)} className="mt-1" /> I reviewed unresolved unknowns and described their effects in my notes.</label>
                  <button disabled={!paper?.spec || !reviewConfirmed || !unknownsReviewed || reviewNotes.trim().length < 40 || busy || !connected} onClick={propose} className="primary-button mt-5 flex items-center gap-2 rounded-lg px-4 py-2.5 text-[12px] font-semibold">{busy ? 'Working locally…' : 'Create rule proposal'} <ArrowRight size={14} /></button>
                </div>
                {proposal && <div className="panel rounded-2xl p-5">
                  <div className="flex items-center justify-between gap-3"><div className="text-sm font-semibold">Constrained rule proposal</div><span className={`rounded-full px-2.5 py-1 text-[10px] ${proposal.supported && !proposal.missing.length ? 'bg-emerald-500/10 text-emerald-400' : 'bg-amber-500/10 text-amber-400'}`}>{proposal.supported && !proposal.missing.length ? 'Review required' : 'Unsupported or incomplete'}</span></div>
                  {proposal.missing.length > 0 && <div className="mt-4 space-y-2">{proposal.missing.map((item, index) => <div key={index} className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-3 text-[11px] leading-5 text-amber-300">{item}</div>)}</div>}
                  {proposal.rules && <>
                    <p className="muted mt-3 text-[11px] leading-5">Compare each rule with the source claim and original PDF. Similar topics are shown for review; they are not verified bindings.</p>
                    <div className="mt-4 space-y-2">{displayedRules.map((item, index) => {
                      const claims = paper?.spec?.claims.filter(claim => claim.topic.toLowerCase().includes(item.topic)) || []
                      return <div key={index} className="grid gap-2 rounded-xl border hairline p-3 sm:grid-cols-2">
                        <div><div className="accent text-[10px] font-semibold uppercase">Proposed {item.label}</div><div className="mt-1 text-xs">{item.text}</div></div>
                        <div className="border-t hairline pt-2 sm:border-l sm:border-t-0 sm:pl-3 sm:pt-0"><div className="soft text-[10px] font-semibold uppercase">Paper claim to verify</div><div className="muted mt-1 text-[11px] leading-5">{claims.length ? claims.map(claim => `${claim.statement} ${claim.pages.length ? `(p. ${claim.pages.join(', ')})` : '(no page cited)'}`).join(' · ') : 'No matching claim identified. Review the PDF and describe this gap below.'}</div></div>
                      </div>
                    })}</div>
                    <details className="mt-4 rounded-xl border hairline p-3"><summary className="cursor-pointer text-xs font-medium">Advanced: inspect or edit exact JSON rules</summary><p className="muted mt-2 text-[11px]">Any edit must be reviewed against the PDF before testing.</p><textarea aria-label="Exact rules to simulate" value={rulesText} onChange={event => { setRulesText(event.target.value); setMappingConfirmed(false) }} rows={11} spellCheck={false} className="input scrollbar mt-3 w-full resize-y rounded-xl p-3 font-mono text-[11px] leading-5" /></details>
                  </>}
                </div>}
                {proposal?.supported && proposal.rules && !proposal.missing.length && <div className="panel rounded-2xl p-5">
                  <div className="text-sm font-semibold">Historical test setup</div>
                  <p className="muted mt-2 text-[11px] leading-5">Choose your daily OHLCV CSV. The software checks its format and source hash. No broker is called.</p>
                  <input ref={csvInput} type="file" accept=".csv,text/csv" className="hidden" onChange={event => uploadCsv(event.target.files?.[0])} />
                  <button disabled={busy} onClick={() => csvInput.current?.click()} className="soft-button mt-4 flex w-full items-center gap-2 rounded-xl p-3 text-left text-xs"><Database size={16} className="accent" />{dataFile ? `${dataFile.rows} rows · ${dataFile.start} to ${dataFile.end}` : 'Choose daily CSV data'}<ChevronRight size={14} className="ml-auto" /></button>
                  <div className="mt-4 grid grid-cols-3 gap-2">
                    {[['Starting cash USD', startingCash, setStartingCash], ['Fee bps', feeBps, setFeeBps], ['Slippage bps', slippageBps, setSlippageBps]].map(([label, value, setter]) => <label key={label as string} className="text-[10px] muted">{label as string}<input value={value as string} onChange={event => (setter as (value: string) => void)(event.target.value)} inputMode="decimal" className="input mt-1 w-full rounded-lg px-2 py-2 text-xs" /></label>)}
                  </div>
                  <label className="mt-4 block text-[11px] font-medium" htmlFor="mapping-notes">Final paper-to-rule mapping notes</label>
                  <textarea id="mapping-notes" value={mappingNotes} onChange={event => setMappingNotes(event.target.value)} rows={4} maxLength={8000} placeholder="Explain exactly how the final rules and assumptions relate to the paper, and any differences (at least 40 characters)." className="input mt-2 w-full resize-y rounded-xl p-3 text-xs leading-5" />
                  <label className="muted mt-3 flex items-start gap-2 text-[11px] leading-5"><input type="checkbox" checked={mappingConfirmed} onChange={event => setMappingConfirmed(event.target.checked)} className="mt-1" /> I reviewed the exact final rules, selected data and assumptions.</label>
                  <label className="muted mt-2 flex items-start gap-2 text-[11px] leading-5"><input type="checkbox" checked={mappingUnknownsReviewed} onChange={event => setMappingUnknownsReviewed(event.target.checked)} className="mt-1" /> I reviewed unresolved unknowns for this test.</label>
                  <button disabled={!dataFile || !mappingConfirmed || !mappingUnknownsReviewed || mappingNotes.trim().length < 40 || busy} onClick={backtest} className="primary-button mt-5 flex items-center gap-2 rounded-lg px-4 py-2.5 text-[12px] font-semibold">{busy ? 'Running checked test…' : 'Run historical backtest'} <ArrowRight size={14} /></button>
                </div>}
              </>}

              {stage === 'results' && <>
                <div className="panel glow rounded-2xl p-6">
                  <div className="mb-5 flex items-center justify-between"><div className="flex items-center gap-2 text-[11px] font-semibold tracking-[.13em] uppercase accent"><Database size={14} /> Saved research</div><span className="soft text-[11px]">{runs.length} available</span></div>
                  <h2 className="text-[19px] font-semibold tracking-tight">{run ? 'Checked historical run' : 'Open a saved result'}</h2>
                  <p className="muted mt-2 text-[12px] leading-6">Saved runs are reproduced and their source files checked before their charts appear.</p>
                  {runs.length ? <div className="mt-5 space-y-2">{runs.map(name => <button key={name} onClick={() => openRun(name)} disabled={busy} className={`soft-button flex w-full items-center gap-3 rounded-xl p-3 text-left ${runName === name ? 'border-violet-500/60' : ''}`}><FolderOpen size={17} className="accent" /><span className="min-w-0 flex-1 truncate text-xs">{name}</span><ChevronRight size={14} /></button>)}</div> : <div className="mt-5 rounded-xl border hairline p-5 text-center"><Database size={20} className="soft mx-auto" /><p className="muted mt-2 text-xs">No saved web-accessible backtests yet.</p></div>}
                </div>
                {run && <div className="panel rounded-2xl p-6">
                  <div className="flex items-center justify-between"><span className="text-xs font-semibold">Historical simulation</span><span className="pill rounded-full px-2.5 py-1 text-[10px] muted">Not trading approval</span></div>
                  <div className="mt-5 grid grid-cols-2 gap-3">
                    {[['Return', formatNumber(run.return_percent, '%')], ['Net P/L', '$' + run.net_profit], ['Max drawdown', formatNumber(run.drawdown_percent, '%')], ['Simulated fills', String(run.fills)]].map(([label, value]) => <div key={label} className="rounded-xl p-3" style={{ background: 'var(--raised)' }}><div className="soft text-[10px] uppercase tracking-wide">{label}</div><div className="mt-1 text-[17px] font-semibold tabular-nums">{value}</div></div>)}
                  </div>
                  <div className="muted mt-4 text-[11px]">Buy and hold: {formatNumber(run.benchmark, '%')} · Fees: ${run.fees} · {run.period.join(' → ')}</div>
                  {run.later && <div className="mt-5 rounded-xl border hairline p-4"><div className="flex items-center justify-between text-xs font-semibold"><span>Later data</span><span className={run.later.conditions_met ? 'text-emerald-400' : 'text-rose-400'}>{run.later.conditions_met ? 'Conditions met' : 'Conditions not met'}</span></div><p className="muted mt-2 text-xs leading-5">Return {run.later.return_percent}% · Drawdown {run.later.drawdown_percent}% · Prior exposure: {run.later.prior_exposure.replaceAll('_', ' ')} (user stated). Passing conditions is not approval.</p></div>}
                  <p className="soft mt-4 text-[11px] leading-5">{run.notice}</p>
                </div>}
                {run && <div className="panel rounded-2xl p-5">
                  <div className="text-sm font-semibold">Check a later period</div>
                  <p className="muted mt-2 text-[11px] leading-5">Freeze your criteria, then evaluate the same saved rules on strictly later daily data. An already seen period is not an unseen holdout.</p>
                  <div className="mt-4 grid grid-cols-2 gap-2">
                    <label className="muted text-[10px]">Instrument (user supplied)<input disabled={planFrozen} value={symbol} onChange={event => setSymbol(event.target.value.toUpperCase())} placeholder="QQQ" maxLength={15} className="input mt-1 w-full rounded-lg px-2 py-2 text-xs" /></label>
                    <label className="muted text-[10px]">Maximum closing drawdown %<input disabled={planFrozen} value={maxDrawdown} onChange={event => setMaxDrawdown(event.target.value)} inputMode="decimal" className="input mt-1 w-full rounded-lg px-2 py-2 text-xs" /></label>
                    <label className="muted text-[10px]">Minimum eligible bars<input disabled={planFrozen} value={minBars} onChange={event => setMinBars(event.target.value)} inputMode="numeric" className="input mt-1 w-full rounded-lg px-2 py-2 text-xs" /></label>
                    <label className="muted text-[10px]">Minimum completed round trips<input disabled={planFrozen} value={minRoundtrips} onChange={event => setMinRoundtrips(event.target.value)} inputMode="numeric" className="input mt-1 w-full rounded-lg px-2 py-2 text-xs" /></label>
                  </div>
                  <button disabled={planFrozen || !symbol || busy} onClick={freezePlan} className="primary-button mt-4 flex items-center gap-2 rounded-lg px-4 py-2.5 text-[12px] font-semibold">{planFrozen ? 'Criteria frozen for this run' : '1. Freeze criteria'} <LockKeyhole size={14} /></button>
                  <input ref={laterInput} type="file" accept=".csv,text/csv" className="hidden" onChange={event => uploadLaterCsv(event.target.files?.[0])} />
                  <button disabled={!planFrozen || busy} onClick={() => laterInput.current?.click()} className="soft-button mt-4 flex w-full items-center gap-2 rounded-xl p-3 text-left text-xs"><Database size={16} className="accent" />{laterFile ? `${laterFile.rows} later rows · ${laterFile.start} to ${laterFile.end}` : '2. Choose later daily CSV'}<ChevronRight size={14} className="ml-auto" /></button>
                  <label className="muted mt-4 block text-[10px]">Have you already seen or used the later data?
                    <select value={priorExposure} onChange={event => setPriorExposure(event.target.value)} className="input mt-1 block w-full rounded-lg px-2 py-2 text-xs">
                      <option value="unknown">Unknown</option><option value="already_seen">Already seen or used</option><option value="not_seen">Not previously seen</option>
                    </select>
                  </label>
                  <label className="muted mt-4 flex items-start gap-2 text-[11px] leading-5"><input type="checkbox" checked={sameSource} onChange={event => setSameSource(event.target.checked)} className="mt-1" /> I checked that both CSVs match this instrument, source and adjustment conventions.</label>
                  <button disabled={!planFrozen || !laterFile || !sameSource || !symbol || busy} onClick={validateLater} className="primary-button mt-5 flex items-center gap-2 rounded-lg px-4 py-2.5 text-[12px] font-semibold">{busy ? 'Evaluating…' : '3. Run later-data check'} <ArrowRight size={14} /></button>
                  <p className="soft mt-3 text-[10px] leading-5">The displayed values are editable examples, not recommended limits. Conditions are checked by Python and do not approve trading.</p>
                </div>}
              </>}

              {stage === 'paper-trading' && <>
                <div className="panel glow rounded-2xl p-6">
                  <div className="flex items-center gap-2 text-[11px] font-semibold tracking-[.13em] uppercase accent"><ShieldCheck size={14} /> Controlled stage</div>
                  <h2 className="mt-5 text-[20px] font-semibold tracking-tight">Paper trading stays supervised</h2>
                  <p className="muted mt-3 text-[13px] leading-6">The web interface does not connect to a broker or submit orders yet. The existing Python desktop workflow retains its separate paper-session controls, limits and explicit approval.</p>
                  <div className="mt-4 rounded-xl border hairline p-4 text-xs leading-6"><div className="font-semibold">To continue a supervised paper test</div><p className="muted mt-1">Open <code className="accent">Start SignalForge Desktop.cmd</code> in the project folder. Review the account, symbol, holdings and fixed limits there before any explicit approval. Opening this page does not connect or place an order.</p></div>
                  <div className="mt-6 space-y-3">{[
                    ['01', 'Review a supported strategy and exact rules'],
                    ['02', 'Check historical and later-data results'],
                    ['03', 'Choose fixed paper limits and explicitly approve'],
                  ].map(([number, text]) => <div key={number} className="flex items-center gap-3 rounded-xl border hairline p-3 text-xs"><span className="accent font-semibold">{number}</span><span>{text}</span></div>)}</div>
                </div>
                <div className="rounded-xl border border-amber-400/20 bg-amber-400/5 p-4 text-[12px] leading-6 text-amber-300"><div className="flex items-center gap-2 font-semibold"><Info size={15} /> No live account state in this site</div><p className="mt-1 opacity-85">A saved result or passing validation report does not show current broker orders, positions or approval. Check the paper account separately before any test.</p></div>
              </>}
            </div>

            <div className="fade-in min-w-0">
              <div className="mb-3 flex items-center gap-1" aria-label="Chart source">
                <button aria-pressed={chartView === 'market'} onClick={() => setChartView('market')} className={`rounded-lg px-3 py-2 text-xs font-medium ${chartView === 'market' ? 'pill accent' : 'soft'}`}>Market chart</button>
                <button aria-pressed={chartView === 'saved'} onClick={() => setChartView('saved')} className={`rounded-lg px-3 py-2 text-xs font-medium ${chartView === 'saved' ? 'pill accent' : 'soft'}`}>Saved backtest + fills</button>
              </div>
              {chartView === 'saved' ?
                <MarketChart data={run} preview={preview && !run} theme={theme} onPreview={() => setPreview(true)} /> :
                <TradingViewChart key={marketSymbol} symbol={marketSymbol} onSymbolChange={setMarketSymbol} theme={theme} />}
            </div>
          </div>
        </div>
      </main>
    </div>
  )
}

export default App
