import React, { useEffect, useRef, useState } from 'react';
import { BarChart2, FileText, MessageSquareText, Radio, Sparkles, TrendingUp } from 'lucide-react';
import { api } from '../api/client';
import { mapBallReplayItem, mapMatchDetail } from '../api/mappers';
import type { BallResponse } from '../api/contracts';
import type { Match } from '../types';
import { useLiveFeed } from '../live/LiveFeedContext';

export const MatchCentre: React.FC<{ match: Match; onOpenPredictions: () => void }> = ({ match: initialMatch, onOpenPredictions }) => {
  const [matchState, setMatchState] = useState(initialMatch);
  const match = matchState.id === initialMatch.id ? matchState : initialMatch;
  const [ballReplay, setBallReplay] = useState<{ matchId: string; balls: BallResponse[] }>({ matchId: initialMatch.id, balls: [] });
  const balls = ballReplay.matchId === initialMatch.id ? ballReplay.balls : [];
  const [tab, setTab] = useState<'commentary'|'scorecard'|'stats'|'predictions'>('commentary'); const [error, setError] = useState<string | null>(null);
  const { balls: liveBalls, commentary, connectionStatus } = useLiveFeed();
  const newestLiveSeq = liveBalls.at(-1)?.seq;
  const detailRequestRevision = useRef(0);
  useEffect(() => {
    const revision = ++detailRequestRevision.current;
    const timer = window.setTimeout(() => {
      api.match(initialMatch.id)
        .then(detail => {
          if (revision === detailRequestRevision.current) {
            setMatchState(mapMatchDetail(detail));
            setError(null);
          }
        })
        .catch(reason => {
          if (revision === detailRequestRevision.current) {
            setError(reason instanceof Error ? reason.message : 'Could not load match details.');
          }
        });
    }, newestLiveSeq === undefined ? 0 : 150);
    return () => {
      window.clearTimeout(timer);
      if (revision === detailRequestRevision.current) detailRequestRevision.current += 1;
    };
  }, [initialMatch.id, newestLiveSeq]);
  useEffect(() => {
    let active = true;
    api.balls(initialMatch.id, 0, 100)
      .then(replay => { if (active) setBallReplay({ matchId: initialMatch.id, balls: replay.balls }); })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : 'Could not load ball replay.'); });
    return () => { active = false; };
  }, [initialMatch.id]);
  const replayItems = balls.map(mapBallReplayItem);
  const items = new Map<number, ReturnType<typeof mapBallReplayItem>>();
  replayItems.forEach((item, index) => items.set(balls[index].seq, item));
  liveBalls.forEach(ball => items.set(ball.seq, mapBallReplayItem(ball)));
  const feed = [...items.entries()].sort((a,b) => a[0]-b[0]).slice(-30).reverse();
  const innings = match.teamA.innings ?? match.teamB.innings;
  const activeBattingName = innings?.teamName;
  return <div className="space-y-6 pb-20">
    <div className="rounded-3xl bg-[#151E27] border border-[#25313D] p-6 lg:p-8 shadow-2xl"><div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-6 border-b border-[#25313D]"><div><div className="text-xs font-medium text-[#8995A3] mb-1">{[match.tournament, match.matchTitle, match.venue].filter(Boolean).join(' · ')}</div><h1 className="text-xl lg:text-2xl font-black">{match.teamA.name} vs {match.teamB.name}</h1></div><span className="px-3 py-1 rounded-full bg-[#B8F34A]/10 border border-[#B8F34A]/30 text-[#B8F34A] text-xs font-bold">{match.status === 'live' ? `LIVE · ${connectionStatus}` : match.status.toUpperCase()}</span></div>
      {error && <p role="alert" className="text-sm text-red-300 pt-4">{error}</p>}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pt-6"><div className="space-y-4">{[match.teamA, match.teamB].map(team => <div key={team.id} className="flex items-center justify-between bg-[#111820] border border-[#25313D] p-4 rounded-2xl"><div className="flex items-center gap-3"><div className={`w-12 h-12 rounded-xl ${team.logoBg} flex items-center justify-center font-extrabold text-white`}>{team.shortName}</div><div><h3 className="font-bold">{team.name}</h3><span className="text-xs text-[#8995A3]">{team.innings ? `Innings ${team.innings.inningsNumber}` : 'No innings data'}</span></div></div><div className="text-right"><div className="text-2xl font-black tabular-nums">{team.score}</div>{team.innings && <div className="text-xs text-[#8995A3]">CRR {match.runRate.toFixed(2)}</div>}</div></div>)}</div><div className="bg-[#111820] border border-[#25313D] rounded-2xl p-5 space-y-3"><div className="text-xs uppercase tracking-wider text-[#8995A3] font-semibold">Match Situation</div><p className="text-sm font-medium leading-relaxed">{match.currentSituation}</p><div className="pt-2 border-t border-[#25313D] flex items-center justify-between text-xs text-[#8995A3]"><span>Venue: {match.venue}</span><span className="text-[#B8F34A]">Over {match.currentOver}</span></div></div></div>
      <div className="mt-6 pt-6 border-t border-[#25313D]"><div className="text-xs font-bold uppercase tracking-wider text-[#8995A3] mb-3">Latest Deliveries</div><div className="flex gap-2 overflow-x-auto pb-2">{feed.slice(0,12).reverse().map(([seq,item]) => <div key={seq} title={item.commentary} className={`w-10 h-10 rounded-xl border flex items-center justify-center font-bold text-sm shrink-0 ${item.isWicket ? 'bg-red-500/20 text-red-400 border-red-500/40' : item.result === '6' ? 'bg-[#B8F34A]/20 text-[#B8F34A] border-[#B8F34A]/40' : item.result === '4' ? 'bg-blue-500/20 text-blue-400 border-blue-500/40' : 'bg-[#111820] border-[#25313D]'}`}>{item.result}</div>)}</div></div>
    </div>
    {innings && <div className="bg-[#151E27] border border-[#25313D] rounded-3xl p-6 shadow-xl"><h3 className="text-base font-bold mb-4">{activeBattingName} Current Innings</h3><div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b border-[#25313D] text-[#8995A3] text-xs uppercase"><th className="pb-3">Batter</th><th className="pb-3 text-right">R</th><th className="pb-3 text-right">B</th><th className="pb-3 text-right">4s</th><th className="pb-3 text-right">6s</th><th className="pb-3 text-right">SR</th></tr></thead><tbody>{innings.batters.map(batter => <tr key={batter.id} className="border-b border-[#25313D]/50"><td className="py-3">{batter.name}{batter.isStriker ? ' *' : ''}</td><td className="py-3 text-right font-bold">{batter.runs}</td><td className="py-3 text-right text-[#8995A3]">{batter.balls}</td><td className="py-3 text-right text-[#8995A3]">{batter.fours}</td><td className="py-3 text-right text-[#8995A3]">{batter.sixes}</td><td className="py-3 text-right text-[#B8F34A]">{batter.strikeRate}</td></tr>)}</tbody></table></div><div className="mt-4 text-sm text-[#8995A3]">Current bowler: <span className="text-[#F5F7FA]">{innings.bowlers[0]?.name ?? 'Unavailable'}</span>{innings.bowlers[0] && ` · ${innings.bowlers[0].overs} ov · ${innings.bowlers[0].runs} runs · ${innings.bowlers[0].wickets} wickets`}</div><button onClick={onOpenPredictions} className="mt-5 w-full flex items-center justify-center gap-2 bg-[#B8F34A] text-[#090D12] font-bold py-3 rounded-2xl text-sm"><Radio className="w-4 h-4" />Predict Next Over</button></div>}
    <div className="space-y-4"><div className="flex items-center gap-2 border-b border-[#25313D] pb-3 overflow-x-auto">{([['commentary','commentary','Live Commentary',MessageSquareText],['scorecard','scorecard','Full Scorecard',FileText],['stats','stats','Match Statistics',BarChart2],['predictions','predict','Over Predictor',TrendingUp]] as const).map(([key,,label,Icon]) => <button key={key} onClick={() => key === 'predictions' ? onOpenPredictions() : setTab(key as typeof tab)} className={`flex items-center gap-2 px-4 py-2.5 rounded-xl font-semibold text-sm whitespace-nowrap ${tab === key ? 'bg-[#B8F34A] text-[#090D12]' : 'bg-[#151E27] text-[#8995A3] border border-[#25313D]'}`}><Icon className="w-4 h-4" />{label}</button>)}</div>
      {tab === 'commentary' && <div className="space-y-3">{feed.length === 0 && <p className="text-sm text-[#8995A3]">No persisted deliveries yet.</p>}{feed.map(([seq,item]) => <div key={seq} className="bg-[#151E27] border border-[#25313D] rounded-2xl p-4 flex items-start gap-4"><div className="w-12 h-12 rounded-xl bg-[#111820] border border-[#25313D] flex items-center justify-center font-extrabold shrink-0">{item.result}</div><div><div className="text-xs font-bold text-[#B8F34A]">Over {item.overNumber} · ball sequence {seq}</div><p className="text-sm mt-1">{item.commentary}</p></div></div>)}{commentary.slice(-5).reverse().map(item => <div key={item.commentary_id} className="bg-[#151E27] border border-[#B8F34A]/20 rounded-2xl p-4"><div className="text-xs font-bold text-[#B8F34A] flex items-center gap-1"><Sparkles className="w-3 h-3" />AI Commentary</div><p className="text-sm mt-1">{item.content}</p></div>)}</div>}
      {tab === 'scorecard' && <div className="bg-[#151E27] border border-[#25313D] rounded-2xl p-5"><h3 className="font-bold mb-2">Current innings scorecard</h3>{innings ? <p className="text-sm text-[#8995A3]">{innings.teamName}: {innings.score.runs}/{innings.score.wickets} ({innings.score.overs} overs). Player names are not available from the current backend contract; player identifiers are shown in the table.</p> : <p className="text-sm text-[#8995A3]">No current innings scorecard available.</p>}</div>}
      {tab === 'stats' && <div className="bg-[#151E27] border border-[#25313D] rounded-2xl p-5"><h3 className="font-bold mb-2">Match Statistics</h3><p className="text-sm text-[#8995A3]">{innings ? `Current run rate ${match.runRate.toFixed(2)}. Legal balls are reported by the backend as cricket overs.` : 'Match statistics are not available yet.'} Partnership and projection metrics are not provided by the backend.</p></div>}
    </div>
  </div>;
};
