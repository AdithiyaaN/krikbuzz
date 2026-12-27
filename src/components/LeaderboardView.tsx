import React, { useEffect, useState } from 'react';
import { Trophy } from 'lucide-react';
import { api } from '../api/client';
import type { LeaderboardEntry } from '../api/contracts';
import { useAuth } from '../auth/AuthContext';

export const LeaderboardView: React.FC = () => {
  const { user } = useAuth();
  const [items, setItems] = useState<LeaderboardEntry[]>([]);
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { let active = true; api.leaderboard(20, offset).then(result => { if (active) { setItems(result.items); setTotal(result.items.length); setError(null); } }).catch(e => active && setError(e instanceof Error ? e.message : 'Could not load leaderboard.')); return () => { active = false; }; }, [offset]);
  return <div className="space-y-6 pb-20 max-w-4xl mx-auto"><div className="rounded-3xl bg-[#151E27] border border-[#25313D] p-6 lg:p-8 shadow-2xl"><div className="pb-6 border-b border-[#25313D]"><div className="flex items-center gap-2 text-xs text-[#B8F34A] font-bold uppercase tracking-wider mb-1"><Trophy className="w-4 h-4" /> Global Rankings</div><h1 className="text-2xl font-black">Krikbuzz Leaderboard</h1></div>{error && <p role="alert" className="mt-5 text-red-300">{error}</p>}{!error && items.length === 0 && <p className="mt-5 text-sm text-[#8995A3]">No leaderboard entries yet.</p>}<div className="pt-6 space-y-2">{items.map(entry => <div key={entry.user_id} className={`flex items-center justify-between p-4 rounded-2xl border ${user?.id === entry.user_id ? 'bg-[#B8F34A]/10 border-[#B8F34A]/50' : 'bg-[#111820] border-[#25313D]'}`}><div className="flex items-center gap-4"><div className="w-8 text-center font-black text-lg text-[#8995A3]">#{entry.rank}</div><div><h4 className="font-bold text-sm flex items-center gap-2">{entry.username}{user?.id === entry.user_id && <span className="px-2 py-0.5 rounded-md bg-[#B8F34A] text-[#090D12] text-[10px] font-extrabold">You</span>}</h4><p className="text-xs text-[#8995A3]">{entry.exact_predictions} exact · {entry.settled_predictions} settled</p></div></div><div className="text-right"><div className="text-base font-extrabold">{entry.total_points} PTS</div><div className="text-xs text-[#B8F34A]">{entry.success_rate}% accuracy</div></div></div>)}</div><div className="flex justify-between pt-5"><button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))} className="text-sm disabled:opacity-40">Previous</button><span className="text-xs text-[#8995A3]">{total ? `${offset + 1}–${offset + total}` : '0 entries'}</span><button disabled={items.length < 20} onClick={() => setOffset(offset + 20)} className="text-sm disabled:opacity-40">Next</button></div></div><p className="text-xs text-[#8995A3]">The backend currently provides the global leaderboard only.</p></div>;
};
