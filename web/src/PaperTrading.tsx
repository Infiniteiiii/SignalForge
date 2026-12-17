import { useCallback, useEffect, useRef, useState } from 'react'
import { Activity, CircleAlert, RefreshCw, ShieldCheck, Square } from 'lucide-react'

type Limits = { max_position_shares: number; max_order_shares: number; max_order_notional: string; max_session_loss: string }
type Policy = { entry_shares: number; interval_seconds: number; duration_minutes: number; max_orders: number; max_spread_bps: string }
type Intent = { symbol: string; side: string; quantity: number; limit_price: string; state: string; broker_status: string | null; filled_qty: number; position_after: number | null }
type PaperStatus = {
  connected: boolean; symbol: string | null; validation_sha256: string | null; run_name: string | null; account_observed_at: string | null;
  account: null | { account_id: string; status: string; blocked: boolean; equity: string; cash: string; positions: { symbol: string; quantity: string }[]; open_order_count: number; notice: string };
  journal: null | { session: { baseline: string; limits: Limits; stopped: boolean }; intents: Intent[] };
  automatic: null | { status: string; active: boolean; message: string; orders_attempted: number; new_orders_enabled: boolean; stop_confirmed: boolean | null; orders_observed_at: string | null }
}
type Approval = { token: string; policy: Policy; account_id: string; validation_sha256: string; limits: Limits; baseline: string; symbol: string }

async function request<T>(path: string, csrf?: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method: csrf ? 'POST' : 'GET', cache: 'no-store',
    headers: csrf ? { 'Content-Type': 'application/json', 'X-SignalForge-CSRF': csrf } : undefined,
    body: csrf ? JSON.stringify(body ?? {}) : undefined,
  })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'The local paper service could not complete this action.')
  return result as T
}

export function PaperTrading({ runName, eligible, onOpenResults }: { runName: string; eligible: boolean; onOpenResults: () => void }) {
  const [csrf, setCsrf] = useState('')
  const [state, setState] = useState<PaperStatus | null>(null)
  const [key, setKey] = useState('')
  const [secret, setSecret] = useState('')
  const [dedicated, setDedicated] = useState(false)
  const [limits, setLimits] = useState({ max_position_shares: '1', max_order_shares: '1', max_order_notional: '1000', max_session_loss: '100' })
  const [policy, setPolicy] = useState({ entry_shares: '1', interval_seconds: '60', duration_minutes: '5', max_orders: '1', max_spread_bps: '20' })
  const [approval, setApproval] = useState<Approval | null>(null)
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [stopping, setStopping] = useState(false)
  const stopVersion = useRef(0)
  const [error, setError] = useState('')
  const refresh = useCallback(() => request<PaperStatus>('/api/paper/status').then(setState).catch(() => {}), [])
  const loadConnection = useCallback(() => {
    return request<{ paper_csrf?: string; paper_orders_available?: boolean }>('/api/status').then(value => {
      if (!value.paper_orders_available || !value.paper_csrf) {
        setCsrf('')
        setError('This local service does not support paper sessions. Restart SignalForge using the current project launcher, then refresh this page.')
        return
      }
      setCsrf(value.paper_csrf)
      setError('')
    }).catch(() => {
      setCsrf('')
      setError('The local Python service is unavailable. Start SignalForge, then retry the connection check.')
    })
  }, [])
  useEffect(() => {
    loadConnection()
    refresh()
  }, [loadConnection, refresh])
  useEffect(() => {
    if (!state?.automatic?.active) return
    const timer = window.setInterval(refresh, 5000)
    return () => window.clearInterval(timer)
  }, [state?.automatic?.active, refresh])

  async function action<T>(path: string, body: object, onSuccess: (value: T) => void) {
    if (!csrf || busy || stopping) return
    const version = stopVersion.current
    setBusy(true); setError('')
    try {
      const result = await request<T>(path, csrf, body)
      if (path === '/api/paper/connect') { setKey(''); setSecret('') }
      if (version === stopVersion.current) onSuccess(result)
      else refresh()
    }
    catch (exc) { setError(exc instanceof Error ? exc.message : 'Paper action failed.'); refresh() }
    finally { setBusy(false) }
  }
  const connect = () => action<PaperStatus>('/api/paper/connect', {
    run_name: runName, key, secret, acknowledged: dedicated,
    limits: { max_position_shares: Number(limits.max_position_shares), max_order_shares: Number(limits.max_order_shares), max_order_notional: limits.max_order_notional, max_session_loss: limits.max_session_loss },
  }, value => { setState(value); setKey(''); setSecret(''); setApproval(null) })
  const prepare = () => action<Approval>('/api/paper/prepare-automation', {
    entry_shares: Number(policy.entry_shares), interval_seconds: Number(policy.interval_seconds),
    duration_minutes: Number(policy.duration_minutes), max_orders: Number(policy.max_orders), max_spread_bps: policy.max_spread_bps,
  }, value => { setApproval(value); setConfirm(false) })
  const start = () => approval && action<PaperStatus>('/api/paper/start-automation', { token: approval.token, confirmed: confirm }, value => {
    setState(value); setApproval(null); setConfirm(false)
  })
  async function stop() {
    if (!csrf || stopping) return
    stopVersion.current += 1
    setStopping(true); setError('')
    try { setState(await request<PaperStatus>('/api/paper/stop', csrf, {})); setApproval(null) }
    catch (exc) { setError(exc instanceof Error ? exc.message : 'Stop could not be confirmed. Check the paper dashboard.'); refresh() }
    finally { setStopping(false) }
  }
  const monitor = () => action<PaperStatus>('/api/paper/monitor', {}, setState)
  const disconnect = () => action<PaperStatus>('/api/paper/disconnect', {}, value => { setState(value); setApproval(null) })

  const input = 'input mt-1 block w-full rounded-lg px-2.5 py-2 text-xs'
  const label = 'muted block text-[11px] leading-5'
  const connectBlockedReason = !runName ? 'Open a saved backtest with a passing later-data check.'
    : !eligible ? 'The selected backtest needs a passing later-data check.'
      : !csrf ? 'The local paper service is not ready.'
        : !key || !secret ? 'Enter both Alpaca paper credentials.'
          : !dedicated ? 'Confirm the instrument, data conventions and dedicated paper account.'
            : stopping ? 'Wait for the stop request to finish.'
              : busy ? 'Wait for the current request to finish.' : ''
  return <div className="space-y-5 text-[12px] leading-6">
    <div className="flex flex-wrap items-start justify-between gap-3 border-b hairline pb-4">
      <div><div className="accent flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.13em]"><ShieldCheck size={14} /> Alpaca paper only</div>
        <h2 className="mt-2 text-xl font-semibold">Supervised paper session</h2>
        <p className="muted mt-1">A passing later-data check and your explicit approval are required. Connecting reads the paper account and starts stopped; it sends no orders. Fresh market data is required before paper checks can start.</p></div>
      {state?.connected && <button onClick={stop} disabled={stopping} className="soft-button flex items-center gap-2 rounded-lg px-3 py-2 font-semibold"><Square size={13} /> {stopping ? 'Stopping…' : 'Stop new orders'}</button>}
    </div>
    {error && <div role="alert" className="rounded-lg border border-red-400/30 px-3 py-2 text-red-400">{error}</div>}
    {state?.connected && state.run_name !== runName && <div className="rounded-lg border border-amber-400/25 p-3 text-amber-300">This connected paper session belongs to a different saved result. Its actual instrument and validation are shown below. Stop and disconnect before connecting the newly selected result.</div>}
    {!runName && !state?.connected && <button className="soft-button rounded-lg px-3 py-2 text-left font-semibold" onClick={onOpenResults}>Open saved results</button>}
    {!state?.connected ? <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className={label}>Paper API key<input className={input} type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)} /></label>
        <label className={label}>Paper API secret<input className={input} type="password" autoComplete="off" value={secret} onChange={e => setSecret(e.target.value)} /></label>
      </div>
      <div><div className="font-semibold">Fixed account limits</div><p className="muted">Editable examples. These remain frozen to the account journal once connected.</p>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          {([['max_position_shares', 'Maximum position shares'], ['max_order_shares', 'Maximum order shares'], ['max_order_notional', 'Maximum order notional ($)'], ['max_session_loss', 'Maximum session loss from baseline ($)']] as const).map(([field, title]) =>
            <label key={field} className={label}>{title}<input className={input} inputMode="decimal" value={limits[field]} onChange={e => setLimits({ ...limits, [field]: e.target.value })} /></label>)}</div></div>
      <label className="flex items-start gap-2"><input type="checkbox" className="mt-1.5" checked={dedicated} onChange={e => setDedicated(e.target.checked)} /><span>I checked the validated instrument and data conventions, and this is a dedicated Alpaca paper account with no unrelated trading.</span></label>
      <button className="primary-button rounded-lg px-4 py-2 font-semibold" disabled={Boolean(connectBlockedReason)} onClick={connect}>Connect stopped paper session</button>
      {connectBlockedReason && <div className="flex items-start gap-2 text-amber-300" role="status"><CircleAlert size={15} className="mt-1 shrink-0" /><span>To connect: {connectBlockedReason} {!csrf && <button type="button" className="underline" onClick={loadConnection}>Retry connection check</button>}</span></div>}
    </div> : <>
      <div className="grid gap-x-6 gap-y-1 border-b hairline pb-4 sm:grid-cols-2">
        <div><span className="muted">Instrument</span> <strong>{state.symbol}</strong></div>
        <div><span className="muted">Paper account</span> <strong>{state.account?.account_id || 'Unavailable'}</strong></div>
        <div><span className="muted">Account read</span> <strong>{state.account_observed_at || 'Unavailable'}</strong></div>
        <div><span className="muted">Status</span> <strong>{state.automatic?.status || (state.journal?.session.stopped ? 'Stopped' : 'Ready')}</strong></div>
        <div><span className="muted">Cash / equity</span> <strong>${state.account?.cash ?? '?'} / ${state.account?.equity ?? '?'}</strong></div>
        <div><span className="muted">Open orders</span> <strong>{state.account?.open_order_count ?? '?'}</strong></div>
        <div><span className="muted">Holdings</span> <strong>{state.account?.positions.length ? state.account.positions.map(p => `${p.symbol} ${p.quantity}`).join(', ') : 'None observed'}</strong></div>
      </div>
      <div className="flex flex-wrap gap-2"><button className="soft-button flex items-center gap-2 rounded-lg px-3 py-2" disabled={busy || stopping} onClick={monitor}><RefreshCw size={13} /> Refresh account and reconcile</button><button className="soft-button rounded-lg px-3 py-2" disabled={busy || stopping || Boolean(state.automatic?.active)} onClick={disconnect}>Disconnect</button></div>
      <p className="muted text-[11px]">Account, positions and orders are separate reads. Stop prevents new intents; an in-flight order can still fill. Stop does not cancel orders or close holdings.</p>
      {state.automatic && <div className="border-y hairline py-3"><div className="flex items-center gap-2 font-semibold"><Activity size={14} /> {state.automatic.status} · {state.automatic.orders_attempted} attempts</div><p className="muted">{state.automatic.message}</p><p className="muted">New orders: {state.automatic.new_orders_enabled ? 'enabled within approved policy' : 'disabled'}. {state.automatic.orders_observed_at && `Order observations: ${state.automatic.orders_observed_at}`}</p></div>}
      <div><div className="font-semibold">Recorded order intents</div>{state.journal?.intents.length ? <div className="mt-2 space-y-2">{state.journal.intents.map((row, index) => <div key={index} className="border-t hairline pt-2">{row.symbol} {row.side} {row.quantity} @ ${row.limit_price} · {row.state} · broker {row.broker_status || 'unknown'} · filled {row.filled_qty} · holdings after {row.position_after ?? 'unconfirmed'}</div>)}</div> : <p className="muted">No order intent recorded in this account session.</p>}</div>
      {!state.automatic?.active && <div className="border-t hairline pt-4"><div className="font-semibold">Automatic paper checks</div><p className="muted">One explicit, bounded approval. A check may submit a paper order immediately after approval. No restart or retry is automatic.</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {([['entry_shares', 'Entry shares (1–1,000,000)'], ['interval_seconds', 'Check interval (30–300 seconds)'], ['duration_minutes', 'Duration (1–390 minutes)'], ['max_orders', 'Maximum attempts (1–20)'], ['max_spread_bps', 'Maximum spread (0–100 bps)']] as const).map(([field, title]) =>
            <label key={field} className={label}>{title}<input className={input} value={policy[field]} inputMode="decimal" onChange={e => { setPolicy({ ...policy, [field]: e.target.value }); setApproval(null) }} /></label>)}</div>
        <button className="soft-button mt-3 rounded-lg px-3 py-2 font-semibold" onClick={prepare} disabled={busy || stopping || state.run_name !== runName}>Review exact approval</button>
      </div>}
      {approval && <div className="rounded-lg border border-amber-400/30 p-4"><div className="font-semibold">Approve automatic PAPER orders?</div>
        <p className="mt-1">{approval.symbol} · account {approval.account_id} · baseline ${approval.baseline} · validation {approval.validation_sha256.slice(0, 12)}…</p>
        <p>Limits: {approval.limits.max_order_shares} shares/order, {approval.limits.max_position_shares} shares held, ${approval.limits.max_order_notional} per order, ${approval.limits.max_session_loss} loss from baseline.</p>
        <p>Policy: {approval.policy.entry_shares} entry shares, every {approval.policy.interval_seconds}s for {approval.policy.duration_minutes}m, at most {approval.policy.max_orders} attempts, spread at most {approval.policy.max_spread_bps} bps.</p>
        <label className="mt-3 flex items-start gap-2"><input className="mt-1.5" type="checkbox" checked={confirm} onChange={e => setConfirm(e.target.checked)} /><span>I approve this exact bounded paper session. It may send paper orders immediately. I will monitor outstanding orders and holdings.</span></label>
        <button className="primary-button mt-3 rounded-lg px-4 py-2 font-semibold" disabled={!confirm || busy || stopping} onClick={start}>Approve and start paper checks</button>
      </div>}
    </>}
  </div>
}
