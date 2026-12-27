import React, { useEffect, useState } from 'react';
import { LogOut, Medal, UserRound } from 'lucide-react';
import { api } from '../api/client';
import type { Prediction, PublicUser } from '../api/contracts';

export const ProfileView: React.FC<{ user: PublicUser; onLogout: () => void }> = ({ user, onLogout }) => {
  const [predictions, setPredictions] = useState<Prediction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    api.matches().then(matches => Promise.all(matches.map(match => api.myPredictions(match.id).catch(() => [] as Prediction[]))))
      .then(groups => { if (active) setPredictions(groups.flat()); })
      .catch(reason => active && setError(reason instanceof Error ? reason.message : 'Could not load prediction history.'))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [user.id]);
  const settled = predictions.filter(item => item.settlement_status === 'settled');
  const points = predictions.reduce((sum, item) => sum + (item.awarded_points ?? 0), 0);
  const correct = predictions.filter(item => item.result === 'exact' || item.result === 'adjacent').length;
  const accuracy = settled.length ? Math.round((correct / settled.length) * 100) : 0;
  const stats = [['Points', points.toLocaleString()], ['Predictions', String(predictions.length)], ['Correct calls', String(correct)], ['Accuracy', `${accuracy}%`]];

  return <div className="space-y-5 pb-10">
    <header className="kb-page-header"><div><p className="kb-kicker">Your account</p><h1 className="kb-title mt-2">Fan profile</h1></div><button onClick={onLogout} className="kb-button-secondary px-3 py-2.5 text-xs"><LogOut className="h-4 w-4" />Sign out</button></header>
    <section className="kb-card p-4 sm:p-6"><div className="flex items-center gap-4 border-b border-[#29302a] pb-5"><span className="grid h-14 w-14 place-items-center border border-[#64774c] bg-[#1c2618] text-[#c8f36c]"><UserRound className="h-6 w-6" /></span><div className="min-w-0"><h2 className="truncate text-lg font-black text-white">{user.username}</h2><p className="mt-1 truncate text-xs text-[#929c93]">{user.email}</p><span className="mt-2 inline-flex items-center gap-1 text-[9px] font-extrabold uppercase tracking-wider text-[#a9c878]"><Medal className="h-3 w-3" />{user.role}</span></div></div><div className="mt-4 grid grid-cols-2 gap-px border border-[#29302a] bg-[#29302a] sm:grid-cols-4">{stats.map(([label, value]) => <div key={label} className="bg-[#0d110f] px-3 py-3"><span className="kb-kicker !text-[9px]">{label}</span><span className="mt-1 block font-mono text-xl font-black text-white kb-tabular">{value}</span></div>)}</div><p className="mt-3 text-[10px] text-[#788479]">Points and accuracy reflect backend-settled predictions.</p></section>
    <section><div className="mb-3"><p className="kb-kicker">Match record</p><h2 className="mt-1 text-base font-extrabold text-white">Prediction history</h2></div>{error && <p role="alert" className="kb-alert px-4 py-3 text-xs">{error}</p>}{loading && <div className="kb-card animate-pulse px-4 py-6 text-xs text-[#89948b]">Loading prediction history…</div>}{!loading && !error && predictions.length === 0 && <div className="kb-empty px-4 py-7 text-sm">No predictions recorded yet.</div>}{!loading && predictions.length > 0 && <div className="grid gap-2 md:grid-cols-2">{predictions.slice().sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 20).map(item => <article key={item.id} className="kb-card flex items-center justify-between gap-3 px-4 py-3"><div><p className="text-xs font-bold text-white">Over {item.over_number} <span className="text-[#627060]">·</span> {item.bucket} runs</p><p className="mt-1 text-[10px] text-[#89948b]">{item.settlement_status}{item.result ? ` · ${item.result}` : ''}</p></div><span className="font-mono text-xs font-black text-[#c8f36c] kb-tabular">{item.awarded_points ?? '—'} pts</span></article>)}</div>}</section>
  </div>;
};
