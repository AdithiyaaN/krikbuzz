import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, Clock, Radio } from 'lucide-react';
import { api } from '../api/client';
import type { Prediction, PredictionBucket, PredictionMarket } from '../api/contracts';
import type { Match } from '../types';
import { useAuth } from '../auth/AuthContext';
import { useLiveFeed } from '../live/LiveFeedContext';

const buckets: { id: PredictionBucket; label: string }[] = [{ id: '0-5', label: '0–5 Runs' }, { id: '6-10', label: '6–10 Runs' }, { id: '11+', label: '11+ Runs' }];
export const PredictionsView: React.FC<{ match: Match; onOpenAuth: () => void }> = ({ match, onOpenAuth }) => {
  const { user } = useAuth();
  const { balls } = useLiveFeed();
  const [markets, setMarkets] = useState<PredictionMarket[]>([]);
  const [history, setHistory] = useState<Prediction[]>([]);
  const [selected, setSelected] = useState<PredictionBucket | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ matchId: string; text: string } | null>(null);
  const latestBallSeq = balls.at(-1)?.seq;
  const refreshRevision = useRef(0);
  const refresh = useCallback(async () => {
    const revision = ++refreshRevision.current;
    try {
      const [nextMarkets, nextHistory] = await Promise.all([
        api.predictionMarkets(match.id),
        user ? api.myPredictions(match.id) : Promise.resolve([] as Prediction[]),
      ]);
      if (revision === refreshRevision.current) {
        setMarkets(nextMarkets);
        setHistory(nextHistory);
        setError(null);
      }
    } catch (reason) {
      if (revision === refreshRevision.current) {
        setError(reason instanceof Error ? reason.message : 'Could not load prediction markets.');
      }
    }
  }, [match.id, user]);
  useEffect(() => {
    void refresh();
    return () => { refreshRevision.current += 1; };
  }, [refresh, latestBallSeq]);
  const market = useMemo(
    () => [...markets].reverse().find(item => item.status === 'open') ?? markets.at(-1),
    [markets],
  );
  const own = history.find(item => item.market_id === market?.id);
  const points = history.reduce((sum, item) => sum + (item.awarded_points ?? 0), 0);
  const submit = async () => {
    if (!market || !selected || !user) { if (!user) onOpenAuth(); return; }
    setBusy(true); setError(null); setNotice(null);
    try { await api.submitPrediction(match.id, market.innings_id, market.over_number, selected); setNotice({ matchId: match.id, text: 'Prediction saved.' }); setSelected(null); await refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not save prediction.'); }
    finally { setBusy(false); }
  };
  return <div className="space-y-8 pb-20 max-w-4xl mx-auto">
    <div className="rounded-3xl bg-gradient-to-r from-[#151E27] to-[#111820] border border-[#25313D] p-6 lg:p-8 shadow-2xl">
      <div className="flex items-center justify-between pb-6 border-b border-[#25313D]"><div><div className="flex items-center gap-2 text-xs text-[#B8F34A] font-bold uppercase tracking-wider mb-1"><Radio className="w-4 h-4" /> Live Over Predictor Arena</div><h1 className="text-2xl font-black">Predict & Win Points</h1></div><div className="text-right"><div className="text-xs text-[#8995A3]">Your Prediction Points</div><div className="text-2xl font-extrabold text-[#B8F34A] tabular-nums">{points.toLocaleString()} PTS</div></div></div>
      <div className="mt-6 bg-[#111820] border border-[#25313D] rounded-2xl p-6 space-y-6">
        {error && <p role="alert" className="text-sm text-red-300">{error}</p>}{notice?.matchId === match.id && <p role="status" className="text-sm text-emerald-300">{notice.text}</p>}
        <div className="flex items-center justify-between gap-4"><div><span className="text-xs text-[#8995A3] font-semibold">Current Match</span><h3 className="text-lg font-bold">{match.teamA.name} vs {match.teamB.name}</h3></div>{market && <span className="px-3 py-1 rounded-full bg-[#B8F34A]/10 border border-[#B8F34A]/30 text-[#B8F34A] text-xs font-bold flex items-center gap-1.5"><Clock className="w-3.5 h-3.5" />Over {market.over_number} · {market.status}</span>}</div>
        {!market ? <p className="text-sm text-[#8995A3]">No prediction market is available for this match.</p> : <>
          <div className="space-y-3"><label className="text-sm font-semibold">How many runs will be scored in Over {market.over_number}?</label><div className="grid grid-cols-1 md:grid-cols-3 gap-4">{buckets.map(bucket => <button key={bucket.id} disabled={market.status !== 'open' || !!own} onClick={() => setSelected(bucket.id)} className={`p-5 rounded-2xl border text-left transition-all ${selected === bucket.id ? 'bg-[#B8F34A]/15 border-[#B8F34A] text-[#F5F7FA]' : 'bg-[#151E27] border-[#25313D] text-[#8995A3] hover:border-[#8995A3]'} disabled:opacity-60`}><div className="text-base font-bold text-[#F5F7FA]">{bucket.label}</div></button>)}</div></div>
          {own && <p className="text-sm text-[#8995A3]">Your prediction: <strong className="text-[#F5F7FA]">{own.bucket}</strong> · {own.settlement_status}{own.awarded_points !== null ? ` · ${own.awarded_points} points` : ''}</p>}
          <button onClick={user ? submit : onOpenAuth} disabled={!!user && (!selected || busy || market.status !== 'open' || !!own)} className="w-full py-4 rounded-2xl font-extrabold text-sm bg-[#B8F34A] disabled:bg-[#151E27] disabled:text-[#8995A3] text-[#090D12]">{!user ? 'Sign in to predict' : busy ? 'Saving…' : own ? 'Prediction Submitted' : market.status === 'open' ? 'Submit Over Prediction' : 'Market Locked'}</button>
        </>}
      </div>
    </div>
    <div className="space-y-4"><h3 className="text-xl font-bold">Your Recent Prediction History</h3>{!user ? <p className="text-sm text-[#8995A3]">Sign in to view your prediction history.</p> : history.length === 0 ? <p className="text-sm text-[#8995A3]">No predictions for this match yet.</p> : history.map(item => <div key={item.id} className="bg-[#151E27] border border-[#25313D] rounded-2xl p-4 flex items-center justify-between"><div className="flex items-center gap-4"><div className="w-10 h-10 rounded-xl flex items-center justify-center bg-[#111820] text-[#B8F34A]">{item.settlement_status === 'settled' ? <CheckCircle2 className="w-5 h-5" /> : <Clock className="w-5 h-5" />}</div><div><div className="font-semibold text-sm">Over {item.over_number}</div><div className="text-xs text-[#8995A3]">Prediction: <span className="text-[#F5F7FA]">{item.bucket}</span></div></div></div><div className="text-right"><div className="text-sm font-extrabold text-[#B8F34A]">{item.awarded_points ?? '—'} PTS</div><div className="text-xs text-[#8995A3] uppercase">{item.result ?? item.settlement_status}</div></div></div>)}</div>
  </div>;
};
