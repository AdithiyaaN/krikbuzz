import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, Check, Clock3, Radio, Sparkles, Trophy } from 'lucide-react';
import { api } from '../api/client';
import type { Prediction, PredictionBucket, PredictionMarket } from '../api/contracts';
import type { Match } from '../types';
import { useAuth } from '../auth/AuthContext';
import { useLiveFeed } from '../live/LiveFeedContext';

const buckets: { id: PredictionBucket; label: string; sub: string }[] = [
  { id: '0-5', label: '0–5', sub: 'A quiet over' },
  { id: '6-10', label: '6–10', sub: 'A productive over' },
  { id: '11+', label: '11+', sub: 'A big over' },
];

export const PredictionsView: React.FC<{ match: Match; onOpenAuth: () => void }> = ({ match, onOpenAuth }) => {
  const { user } = useAuth();
  const { balls } = useLiveFeed();
  const [markets, setMarkets] = useState<PredictionMarket[]>([]);
  const [history, setHistory] = useState<Prediction[]>([]);
  const [selected, setSelected] = useState<PredictionBucket | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const latestBall = balls.filter(ball => ball.match_id === match.id).at(-1);
  const latestOverKey = latestBall ? `${latestBall.innings ?? 0}:${latestBall.over}` : 'initial';
  const refreshRevision = useRef(0);
  const refresh = useCallback(async () => {
    const revision = ++refreshRevision.current;
    try {
      const [nextMarkets, nextHistory] = await Promise.all([
        api.predictionMarkets(match.id),
        user ? api.myPredictions(match.id) : Promise.resolve([] as Prediction[]),
      ]);
      if (revision === refreshRevision.current) { setMarkets(nextMarkets); setHistory(nextHistory); setError(null); setLoading(false); }
    } catch (reason) {
      if (revision === refreshRevision.current) { setError(reason instanceof Error ? reason.message : 'Could not load prediction markets.'); setLoading(false); }
    }
  }, [match.id, user]);
  useEffect(() => { void refresh(); return () => { refreshRevision.current += 1; }; }, [refresh, latestOverKey]);
  const market = useMemo(() => [...markets].reverse().find(item => item.status === 'open') ?? markets.at(-1), [markets]);
  const own = history.find(item => item.market_id === market?.id);
  const points = history.reduce((sum, item) => sum + (item.awarded_points ?? 0), 0);
  const submit = async () => {
    if (!market || !selected || !user) { if (!user) onOpenAuth(); return; }
    setBusy(true); setError(null); setNotice(null);
    try { await api.submitPrediction(match.id, market.innings_id, market.over_number, selected); setNotice('Prediction locked in.'); setSelected(null); await refresh(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not save your prediction.'); }
    finally { setBusy(false); }
  };

  return <div className="space-y-6 pb-10">
    <header className="kb-page-header"><div><p className="kb-kicker">Read the over</p><h1 className="kb-title mt-2">Predict the next passage</h1><p className="mt-2 text-sm text-[#9aa59c]">Call the runs. Earn points against the match.</p></div><div className="flex items-center gap-3 border border-[#303831] bg-[#101512] px-4 py-3"><Trophy className="h-5 w-5 text-[#c8f36c]" /><div><span className="kb-kicker !text-[9px]">Your points</span><span className="mt-0.5 block font-mono text-lg font-black text-white kb-tabular">{points.toLocaleString()}</span></div></div></header>

    <section className="kb-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#29302a] bg-[#141a14] px-4 py-4 sm:px-6"><div className="flex items-center gap-3"><span className="grid h-10 w-10 place-items-center border border-[#3a4a31] bg-[#1b2619] text-[#c8f36c]"><Radio className="h-5 w-5" /></span><div><p className="kb-kicker">Match market</p><h2 className="mt-1 text-sm font-extrabold text-white">{match.teamA.name} <span className="text-[#657164]">v</span> {match.teamB.name}</h2></div></div>{market && <span className={`kb-pill ${market.status === 'open' ? 'kb-pill-live' : ''}`}><span className={`h-1.5 w-1.5 rounded-full ${market.status === 'open' ? 'bg-[#c8f36c]' : 'bg-[#788279]'}`} />Over {market.over_number} · {market.status === 'open' ? 'Open' : market.status === 'locked' ? 'Locked' : 'Settled'}</span>}</div>
      <div className="p-4 sm:p-6 lg:p-7">
        {error && <p role="alert" className="kb-alert mb-4 px-4 py-3 text-xs">{error}</p>}
        {notice && <p role="status" className="mb-4 border border-[#3c5932] bg-[#142012] px-4 py-3 text-xs text-[#d2f28c]">{notice}</p>}
        {loading && !market ? <div className="animate-pulse py-10 text-sm text-[#9aa59c]">Loading live market…</div> : !market ? <div className="kb-empty px-4 py-8 text-sm">No over market is currently available for this match.</div> : <>
          <div className="flex flex-wrap items-end justify-between gap-3"><div><p className="kb-kicker">Make your call</p><h3 className="mt-2 text-xl font-extrabold tracking-tight text-white sm:text-2xl">How many runs in over {market.over_number}?</h3></div><span className="text-[10px] font-semibold text-[#859084]">One prediction per over</span></div>
          <div className="mt-5 grid gap-2 sm:grid-cols-3">
            {buckets.map(bucket => <button key={bucket.id} disabled={market.status !== 'open' || !!own || busy} aria-pressed={selected === bucket.id} onClick={() => setSelected(bucket.id)} className={`group min-h-28 border p-4 text-left transition-colors ${selected === bucket.id ? 'border-[#c8f36c] bg-[#1d2919]' : 'border-[#313a32] bg-[#0c100e] hover:border-[#718064]'} disabled:cursor-not-allowed disabled:opacity-55`}>
              <span className="flex items-start justify-between"><span className={`font-mono text-2xl font-black tracking-[-.07em] kb-tabular ${selected === bucket.id ? 'text-[#d7fa8d]' : 'text-white'}`}>{bucket.label}</span>{selected === bucket.id && <span className="grid h-6 w-6 place-items-center bg-[#c8f36c] text-[#0a1009]"><Check className="h-4 w-4" /></span>}</span><span className="mt-4 block text-[10px] font-semibold text-[#8f998f]">{bucket.sub}</span>
            </button>)}
          </div>
          {own && <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-l-2 border-[#c8f36c] bg-[#151b15] px-4 py-3 text-xs"><span className="text-[#adb7ab]">Your call: <strong className="font-mono text-white">{own.bucket}</strong> · {own.settlement_status}</span><span className="font-bold text-[#c8f36c]">{own.awarded_points !== null ? `${own.awarded_points} pts` : 'Awaiting result'}</span></div>}
          <div className="mt-5 flex flex-col-reverse gap-3 border-t border-[#29302a] pt-4 sm:flex-row sm:items-center sm:justify-between"><span className="text-[10px] leading-4 text-[#849085]">{market.status === 'open' ? 'Open now · locks when the over begins.' : market.status === 'locked' ? 'This market is locked because the over has begun.' : 'This over has been settled; the result is below.'}</span><button onClick={user ? submit : onOpenAuth} disabled={!!user && (!selected || busy || market.status !== 'open' || !!own)} className="kb-button-primary w-full px-5 py-3 text-xs sm:w-auto">{!user ? 'Sign in to predict' : busy ? 'Saving prediction…' : own ? 'Prediction submitted' : market.status === 'open' ? 'Lock in prediction' : market.status === 'locked' ? 'Market locked' : 'Market settled'} <ArrowUpRight className="h-4 w-4" /></button></div>
        </>}
      </div>
    </section>

    <section aria-label="Prediction scoring" className="kb-card grid gap-3 px-4 py-4 sm:grid-cols-[1fr_auto] sm:items-center sm:px-5"><div><p className="kb-kicker">How points work</p><p className="mt-1 text-xs leading-5 text-[#c0c9be]">Exact bucket earns <strong className="text-white">10 points</strong>; an adjacent bucket earns <strong className="text-white">3 points</strong>; a non-adjacent bucket earns <strong className="text-white">0 points</strong>.</p></div><span className="text-[10px] text-[#849085]">Settled after the over ends</span></section>

    <section><div className="mb-3 flex items-center justify-between gap-3"><div><p className="kb-kicker">Your record</p><h2 className="mt-1 text-base font-extrabold text-white">Recent predictions</h2></div><span className="text-[10px] text-[#869187]">Settlement comes from persisted deliveries</span></div>
      {!user ? <div className="kb-empty px-4 py-6 text-sm">Sign in to view your prediction history.</div> : history.length === 0 ? <div className="kb-empty px-4 py-6 text-sm">No predictions for this match yet.</div> : <div className="grid gap-2 md:grid-cols-2">{history.map(item => <article key={item.id} className="kb-card flex items-center justify-between gap-3 px-4 py-3"><div className="flex min-w-0 items-center gap-3"><span className="grid h-9 w-9 shrink-0 place-items-center border border-[#333b34] bg-[#0d110f] text-[#c8f36c]">{item.settlement_status === 'settled' ? <Check className="h-4 w-4" /> : <Clock3 className="h-4 w-4" />}</span><div className="min-w-0"><p className="truncate text-xs font-bold text-white">Over {item.over_number} <span className="text-[#778277]">·</span> {item.bucket} runs</p><p className="mt-1 text-[10px] text-[#8e998f]">{item.result ?? item.settlement_status}</p></div></div><span className="shrink-0 font-mono text-xs font-black text-[#c8f36c] kb-tabular">{item.awarded_points ?? '—'} pts</span></article>)}</div>}
    </section>
    <div className="flex items-start gap-2 text-[10px] leading-4 text-[#758075]"><Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0" />Predictions are scored after the over is complete. Markets and settled points come from the backend.</div>
  </div>;
};
