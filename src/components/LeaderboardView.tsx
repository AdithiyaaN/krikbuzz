import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, Crown, Medal, Trophy } from 'lucide-react';
import { api } from '../api/client';
import type { LeaderboardEntry } from '../api/contracts';
import { useAuth } from '../auth/AuthContext';

export const LeaderboardView: React.FC = () => {
  const { user } = useAuth();
  const [items, setItems] = useState<LeaderboardEntry[]>([]);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    setLoading(true);
    api.leaderboard(20, offset).then(result => { if (active) { setItems(result.items); setError(null); } })
      .catch(reason => active && setError(reason instanceof Error ? reason.message : 'Could not load leaderboard.'))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [offset]);

  return <div className="space-y-5 pb-10">
    <header className="kb-page-header"><div><p className="kb-kicker">Season table</p><h1 className="kb-title mt-2">Fan leaderboard</h1><p className="mt-2 text-sm text-[#9aa59c]">Points earned from settled over predictions.</p></div><div className="hidden items-center gap-2 border border-[#313a32] bg-[#111615] px-4 py-3 sm:flex"><Trophy className="h-5 w-5 text-[#c8f36c]" /><span className="text-[10px] font-extrabold uppercase tracking-widest text-[#d9e0d7]">Global standings</span></div></header>
    <section className="kb-card overflow-hidden">
      <div className="grid grid-cols-[44px_1fr_82px] gap-3 border-b border-[#2a312b] bg-[#151a16] px-3 py-3 text-[9px] font-extrabold uppercase tracking-[.12em] text-[#89948b] sm:grid-cols-[64px_1fr_120px_110px] sm:px-5"><span>Rank</span><span>Supporter</span><span className="text-right">Points</span><span className="hidden text-right sm:block">Accuracy</span></div>
      {error && <p role="alert" className="kb-alert m-4 px-4 py-3 text-xs">{error}</p>}
      {loading && <div className="animate-pulse px-4 py-9 text-sm text-[#97a197]">Loading rankings…</div>}
      {!loading && !error && items.length === 0 && <div className="kb-empty m-4 px-4 py-8 text-center text-sm">No prediction scores have been recorded yet.</div>}
      {!loading && !error && items.map(entry => {
        const isYou = user?.id === entry.user_id;
        const RankIcon = entry.rank === 1 ? Crown : entry.rank <= 3 ? Medal : null;
        return <article key={entry.user_id} className={`grid grid-cols-[44px_1fr_82px] items-center gap-3 border-b border-[#252c28] px-3 py-4 last:border-0 sm:grid-cols-[64px_1fr_120px_110px] sm:px-5 ${isYou ? 'bg-[#1b2418]' : ''}`}>
          <span className={`flex items-center gap-1 font-mono text-sm font-black kb-tabular ${entry.rank <= 3 ? 'text-[#d2f28c]' : 'text-[#89948b]'}`}>{RankIcon && <RankIcon className="h-4 w-4" />}{entry.rank}</span>
          <div className="flex min-w-0 items-center gap-3"><span className={`grid h-9 w-9 shrink-0 place-items-center border text-xs font-black ${isYou ? 'border-[#c8f36c] bg-[#c8f36c] text-[#10160e]' : 'border-[#394139] bg-[#1a201b] text-[#ced6cc]'}`}>{entry.username.slice(0, 1).toUpperCase()}</span><div className="min-w-0"><p className="truncate text-xs font-extrabold text-white sm:text-sm">{entry.username}{isYou && <span className="ml-2 text-[9px] font-bold uppercase tracking-wider text-[#c8f36c]">You</span>}</p><p className="mt-1 truncate text-[10px] text-[#8d978d]">{entry.exact_predictions} exact <span className="px-1 text-[#596259]">·</span> {entry.settled_predictions} settled</p></div></div>
          <span className="text-right font-mono text-sm font-black text-white kb-tabular">{entry.total_points.toLocaleString()} <span className="text-[9px] font-bold text-[#929c93]">PTS</span></span>
          <span className="hidden text-right font-mono text-xs font-bold text-[#c8f36c] kb-tabular sm:block">{entry.success_rate}%</span>
        </article>;
      })}
      <div className="flex items-center justify-between border-t border-[#2a312b] px-3 py-3 sm:px-5"><span className="text-[10px] text-[#89948b]">Page {Math.floor(offset / 20) + 1} <span className="text-[#596259]">·</span> {items.length} entries</span><div className="flex gap-2"><button disabled={offset === 0 || loading} onClick={() => setOffset(Math.max(0, offset - 20))} className="kb-button-secondary px-3 py-2 text-[10px] disabled:opacity-40"><ArrowLeft className="h-3.5 w-3.5" />Previous</button><button disabled={items.length < 20 || loading} onClick={() => setOffset(offset + 20)} className="kb-button-secondary px-3 py-2 text-[10px] disabled:opacity-40">Next<ArrowRight className="h-3.5 w-3.5" /></button></div></div>
    </section>
    <p className="text-[10px] leading-4 text-[#778278]">The backend currently exposes a global leaderboard.</p>
  </div>;
};
