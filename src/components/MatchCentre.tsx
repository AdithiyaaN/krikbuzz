import React, { useEffect, useRef, useState } from 'react';
import { ArrowRight, BarChart3, CircleDot, FileText, MessageSquareText, Radio, Sparkles, Target } from 'lucide-react';
import { api } from '../api/client';
import { mapBallReplayItem, mapMatchDetail } from '../api/mappers';
import type { BallResponse } from '../api/contracts';
import type { Match } from '../types';
import { useLiveFeed } from '../live/LiveFeedContext';
import { useAuth } from '../auth/AuthContext';

type CentreTab = 'commentary' | 'scorecard' | 'stats';

export const MatchCentre: React.FC<{ match: Match; cycleId?: string; onOpenPredictions: () => void; onOpenAuth: () => void }> = ({ match: initialMatch, cycleId, onOpenPredictions, onOpenAuth }) => {
  const [matchState, setMatchState] = useState(initialMatch);
  const match = matchState.id === initialMatch.id ? matchState : initialMatch;
  const [ballReplay, setBallReplay] = useState<{ matchId: string; balls: BallResponse[] }>({ matchId: initialMatch.id, balls: [] });
  const [tab, setTab] = useState<CentreTab>('commentary');
  const [error, setError] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(true);
  const { balls: liveBalls, commentary, connectionStatus, matchState: liveMatchState } = useLiveFeed();
  const { user } = useAuth();
  const newestLiveSeq = liveBalls.at(-1)?.seq;
  const detailRequestRevision = useRef(0);
  const lifecycleRef = useRef<{ cycleId: string | null; cycleStatus: string | null; inningsId: string | null; inningsNumber: number | null } | null>(null);
  const modalRef = useRef<HTMLDivElement>(null);
  const modalReturnFocus = useRef<HTMLElement | null>(null);
  const [completionOpen, setCompletionOpen] = useState(false);
  const [transitionNotice, setTransitionNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setDetailLoading(true);
    api.balls(initialMatch.id, 0, 1)
      .then(snapshot => api.balls(initialMatch.id, Math.max(0, snapshot.latest_seq - 100), 100))
      .then(replay => { if (active) setBallReplay({ matchId: initialMatch.id, balls: replay.balls }); })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : 'Could not load ball replay.'); });
    return () => { active = false; };
  }, [initialMatch.id]);

  useEffect(() => {
    const revision = ++detailRequestRevision.current;
    const timer = window.setTimeout(() => {
      api.match(initialMatch.id, cycleId)
        .then(detail => {
          if (revision === detailRequestRevision.current) {
            setMatchState(mapMatchDetail(detail));
            setError(null);
            setDetailLoading(false);
          }
        })
        .catch(reason => {
          if (revision === detailRequestRevision.current) {
            setError(reason instanceof Error ? reason.message : 'Could not load match details.');
            setDetailLoading(false);
          }
        });
    }, newestLiveSeq === undefined ? 0 : 180);
    return () => {
      window.clearTimeout(timer);
      if (revision === detailRequestRevision.current) detailRequestRevision.current += 1;
    };
  }, [cycleId, initialMatch.id, newestLiveSeq, liveMatchState]);

  useEffect(() => {
    if (!completionOpen) return;
    const dialog = modalRef.current;
    const focusables = () => [...(dialog?.querySelectorAll<HTMLElement>('button:not([disabled]), a[href]') ?? [])];
    focusables()[0]?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); setCompletionOpen(false); return; }
      if (event.key !== 'Tab') return;
      const items = focusables();
      if (!items.length) { event.preventDefault(); return; }
      const first = items[0];
      const last = items.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      modalReturnFocus.current?.focus();
    };
  }, [completionOpen]);

  const replayItems = ballReplay.matchId === initialMatch.id ? ballReplay.balls.map(mapBallReplayItem) : [];
  const sequenceItems = new Map<number, ReturnType<typeof mapBallReplayItem>>();
  replayItems.forEach((item, index) => sequenceItems.set(ballReplay.balls[index].seq, item));
  liveBalls.filter(ball => ball.match_id === initialMatch.id).forEach(ball => sequenceItems.set(ball.seq, mapBallReplayItem(ball)));
  const allFeed = [...sequenceItems.entries()].sort((a, b) => a[0] - b[0]).slice(-100).reverse();
  const innings = match.cycle?.innings.find(item => item.status === 'in_progress')
    ?? match.cycle?.innings.at(-1)
    ?? match.teamA.innings ?? match.teamB.innings;
  const feed = allFeed.filter(([, item]) => !innings || item.inningsId === innings.id).slice(0, 30);
  const activeTeam = innings?.teamName;
  const activeBatters = innings?.batters.filter(batter => batter.status === 'striker' || batter.status === 'non_striker') ?? [];
  const cycle = match.cycle;
  const completionKey = cycle ? `krikbuzz.match-completed.${initialMatch.id}.${cycle.id}` : '';
  const resultScores = cycle?.innings ?? [];

  useEffect(() => {
    if (!match.cycle) return;
    const next = {
      cycleId: match.cycle.id,
      cycleStatus: match.cycle.status,
      inningsId: innings?.id ?? null,
      inningsNumber: innings?.inningsNumber ?? null,
    };
    const previous = lifecycleRef.current;
    if (previous) {
      if (previous.cycleId && previous.cycleId !== next.cycleId) {
        setTransitionNotice(`NEW MATCH · Cycle ${match.cycle.number} · ${match.teamA.name} v ${match.teamB.name}${match.venue ? ` · ${match.venue}` : ''}`);
        setCompletionOpen(false);
      } else if (previous.inningsId !== next.inningsId && next.inningsNumber === 2 && previous.inningsNumber === 1) {
        setTransitionNotice(`INNINGS BREAK · ${innings?.teamName ?? 'Second innings'}${innings?.target ? ` chase begins · Target ${innings.target}` : ' begin the second innings'}`);
      }
      if (previous.cycleId === next.cycleId && previous.cycleStatus !== 'completed' && next.cycleStatus === 'completed') {
        let shown = false;
        try { shown = window.localStorage.getItem(completionKey) === 'shown'; } catch { /* session still guards the mounted view */ }
        if (!shown) {
          try { window.localStorage.setItem(completionKey, 'shown'); } catch { /* in-memory transition guard remains active */ }
          modalReturnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
          setCompletionOpen(true);
        }
      }
    }
    lifecycleRef.current = next;
  }, [completionKey, innings, match.cycle, match.teamA.name, match.teamB.name, match.venue]);
  const connectionCopy = !user ? 'Sign in for live updates' : connectionStatus === 'connected' ? 'Live feed connected' : connectionStatus === 'connecting' ? 'Connecting to live feed' : connectionStatus === 'reconnecting' ? 'Reconnecting · replay enabled' : 'Live feed offline';
  const connectionHealthy = !!user && connectionStatus === 'connected';

  return <div className="space-y-5 pb-10">
    <section className="relative overflow-hidden border border-[#343d32] bg-[#111613]">
      <div className="absolute inset-x-0 top-0 h-[3px] bg-[#c8f36c]" />
      <div className="p-4 pt-6 sm:p-6 sm:pt-7 lg:p-8 lg:pt-9">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[#29302a] pb-5">
          <div className="min-w-0"><p className="kb-kicker">{match.tournament || 'Krikbuzz match centre'} <span className="px-1 text-[#566056]">/</span> {match.slug}</p><h1 className="mt-2 truncate text-xl font-extrabold tracking-[-.035em] text-white sm:text-2xl">{match.teamA.name} <span className="font-serif font-normal italic text-[#6f7b6e]">v</span> {match.teamB.name}</h1><p className="mt-2 text-xs text-[#9aa59c]">{match.venue || 'Venue unavailable'} <span className="px-1.5 text-[#566056]">·</span> Innings {innings?.inningsNumber ?? match.currentScore?.match(/innings (\d+)/i)?.[1] ?? '—'}</p></div>
          <div className="flex flex-col items-start gap-2 sm:items-end"><span className={`kb-pill ${match.status === 'live' ? 'kb-pill-live' : ''}`}>{match.status === 'live' ? <><span className="kb-live-dot" />LIVE</> : match.status}</span><span className={`flex items-center gap-2 text-[10px] font-bold ${connectionHealthy ? 'text-[#c8f36c]' : 'text-[#9aa59c]'}`}><span className={`h-1.5 w-1.5 rounded-full ${connectionHealthy ? 'bg-[#c8f36c]' : 'bg-[#849085]'}`} />{connectionCopy}</span>{!user && <button onClick={onOpenAuth} className="text-[10px] font-bold text-[#c8f36c] underline underline-offset-2">Sign in for live updates</button>}</div>
        </div>

        {error && <p role="alert" className="kb-alert mt-4 px-4 py-3 text-xs">{error}</p>}
        <div className="grid gap-6 pt-5 lg:grid-cols-[1.25fr_.75fr] lg:items-center">
          <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 sm:gap-5">
            {[match.teamA, match.teamB].map((team, index) => <React.Fragment key={team.id}>
              {index === 1 && <span className="text-center font-serif text-xl italic text-[#657164]">v</span>}
              <div className={`min-w-0 ${index === 1 ? 'text-right' : ''}`}>
                <div className={`flex items-center gap-3 ${index === 1 ? 'justify-end' : ''}`}><span className={`grid h-11 w-11 shrink-0 place-items-center border border-white/10 ${team.logoBg} text-xs font-black text-white sm:h-14 sm:w-14 sm:text-sm`}>{team.shortName}</span><span className="min-w-0"><span className="block truncate text-[11px] font-extrabold uppercase tracking-[.1em] text-[#e6ece4] sm:text-sm">{team.name}</span><span className="mt-1 block text-[9px] font-bold uppercase tracking-wider text-[#7f8b7f]">{team.innings ? 'Batting' : 'Team'}</span></span></div>
                {team.innings && <div className={`mt-4 font-mono text-[clamp(1.65rem,4vw,2.7rem)] font-black leading-none tracking-[-.08em] text-white kb-tabular ${index === 1 ? 'text-right' : ''}`}>{team.innings.score.runs}/{team.innings.score.wickets}<span className="ml-2 text-[11px] font-semibold tracking-normal text-[#96a095]">({team.innings.score.overs})</span></div>}
              </div>
            </React.Fragment>)}
          </div>
          <div className="border-t border-[#29302a] pt-5 lg:border-l lg:border-t-0 lg:pl-7 lg:pt-0">
            <p className="kb-kicker">{activeTeam ? `${activeTeam} · current innings` : 'Current innings'}</p>
            <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <span className="font-mono text-[clamp(2.3rem,6vw,3.9rem)] font-black leading-none tracking-[-.09em] text-[#f5f7f2] kb-tabular">{innings ? `${innings.score.runs}/${innings.score.wickets}` : match.currentScore?.split(' (')[0] ?? '—'}</span>
              <span className="text-sm font-semibold text-[#abb5aa]">{innings ? `${innings.score.overs} overs` : ''}</span>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-px border border-[#29302a] bg-[#29302a] sm:grid-cols-4 lg:grid-cols-2 xl:grid-cols-4">
              <div className="bg-[#0d110f] px-3 py-2.5"><span className="kb-kicker !text-[9px]">Overs</span><span className="mt-1 block font-mono text-sm font-bold text-white kb-tabular">{innings?.score.overs ?? '—'}</span></div>
              <div className="bg-[#0d110f] px-3 py-2.5"><span className="kb-kicker !text-[9px]">CRR</span><span className="mt-1 block font-mono text-sm font-bold text-white kb-tabular">{innings ? match.runRate.toFixed(2) : '—'}</span></div>
              <div className="bg-[#0d110f] px-3 py-2.5"><span className="kb-kicker !text-[9px]">Target</span><span className="mt-1 block font-mono text-sm font-bold text-white kb-tabular">{innings?.target ?? '—'}</span></div>
              <div className="bg-[#0d110f] px-3 py-2.5"><span className="kb-kicker !text-[9px]">Required RR</span><span className="mt-1 block font-mono text-sm font-bold text-white kb-tabular">{match.requiredRunRate === undefined ? '—' : match.requiredRunRate.toFixed(2)}</span></div>
            </div>
          </div>
        </div>
        {innings?.target && <p className="mt-5 border-l-2 border-[#c8f36c] bg-[#151b15] px-3 py-2 text-xs text-[#ccd5c8]">Target <strong className="font-mono text-white">{innings.target}</strong>{match.requiredRunRate === undefined ? '' : <> · Required run rate <strong className="font-mono text-white">{match.requiredRunRate.toFixed(2)}</strong></>}</p>}
      </div>
    </section>

    {transitionNotice && <div role="status" className="border border-[#586c39] bg-[#172015] px-4 py-3 text-xs font-bold uppercase tracking-wide text-[#d8f7a0]">{transitionNotice}<button className="ml-3 text-[#aebba7] underline underline-offset-2" onClick={() => setTransitionNotice(null)}>Dismiss</button></div>}
    {cycle?.status === 'completed' && <section className="kb-card border-[#586c39] bg-[#141b12] p-4 sm:p-5" aria-labelledby="completed-result-heading">
      <p className="kb-kicker">Cycle {cycle.number} · final result</p>
      <h2 id="completed-result-heading" className="mt-1 text-lg font-black uppercase tracking-wide text-white">{cycle.result || 'Match finished'}</h2>
      <div className="mt-3 flex flex-wrap gap-2">{resultScores.map(score => <span key={score.id} className="border border-[#374332] bg-[#0d110f] px-3 py-2 text-xs text-[#dce3db]">{score.teamName} <strong className="ml-1 font-mono text-white">{score.score.runs}/{score.score.wickets}</strong> <span className="text-[#879284]">({score.score.overs})</span></span>)}</div>
      <button onClick={() => setTab('scorecard')} className="kb-button-secondary mt-4 px-3 py-2 text-xs">View final scorecard</button>
    </section>}

    {innings && innings.status === 'in_progress' && <section className="kb-card overflow-hidden border-[#53673b]" aria-labelledby="crease-heading">
      <div className="flex items-end justify-between gap-3 border-b border-[#29302a] bg-[#151b14] px-4 py-3 sm:px-5"><div><p className="kb-kicker text-[#c8f36c]">Batting now</p><h2 id="crease-heading" className="mt-1 text-base font-black uppercase tracking-wide text-white">At the crease</h2></div><span className="text-[10px] font-semibold text-[#9aa59c]">{activeBatters.length} active batters</span></div>
      {activeBatters.length === 2 ? <div className="grid gap-px bg-[#29302a] sm:grid-cols-2">{activeBatters.map(batter => <article key={batter.id} className="bg-[#0d110f] p-4 sm:p-5"><div className="flex items-center justify-between gap-3"><h3 className="text-base font-extrabold text-white">{batter.name}</h3><span className={`border px-2 py-1 text-[9px] font-black uppercase tracking-wider ${batter.status === 'striker' ? 'border-[#839d4d] bg-[#202c17] text-[#d4f68b]' : 'border-[#414a40] text-[#bbc5b8]'}`}>{batter.status === 'striker' ? 'On strike' : 'Non-striker'}</span></div><div className="mt-4 grid grid-cols-3 gap-2 text-center">{[['Runs', batter.runs], ['Balls', batter.balls], ['4s / 6s', `${batter.fours} / ${batter.sixes}`], ['Strike rate', batter.strikeRate.toFixed(1)]].map(([label, value]) => <div key={String(label)} className="border-t border-[#252d26] pt-2 text-left"><span className="kb-kicker !text-[9px]">{label}</span><strong className="mt-1 block font-mono text-sm text-white kb-tabular">{value}</strong></div>)}</div></article>)}</div> : <p className="px-4 py-4 text-xs text-[#aeb8aa]">Authoritative batter state is temporarily unavailable. The scorecard remains available below.</p>}
    </section>}

    <section className="kb-card px-4 py-4 sm:px-5" aria-labelledby="recent-over-heading">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><p className="kb-kicker">Ball by ball</p><h2 id="recent-over-heading" className="mt-1 text-sm font-extrabold text-white">Recent deliveries</h2></div><span className="text-[10px] font-semibold text-[#849085]">Newest first · persisted sequence</span></div>
      {feed.length ? <div className="kb-scroll-row mt-4 flex gap-2 overflow-x-auto pb-1" aria-label="Recent delivery results">
        {feed.slice(0, 18).map(([seq, item]) => <div key={seq} title={`${item.commentary} Sequence ${seq}`} className={`grid h-11 min-w-11 shrink-0 place-items-center border px-2 text-xs font-black kb-tabular ${item.isWicket ? 'border-[#a54d48] bg-[#522421] text-[#ffb9ad]' : item.result === '6' ? 'border-[#b4d967] bg-[#26351e] text-[#d9fa91]' : item.result === '4' ? 'border-[#869955] bg-[#242c1a] text-[#d5e8a2]' : 'border-[#343c35] bg-[#0c100e] text-[#d9ded8]'}`}>
          <span>{item.result}</span><span className="mt-0.5 text-[8px] font-semibold text-current/70">{item.overNumber}</span>
        </div>)}
      </div> : <p className="kb-empty mt-4 px-4 py-5 text-xs">{detailLoading ? 'Loading persisted deliveries…' : 'No persisted deliveries are available yet.'}</p>}
    </section>

    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(280px,.55fr)]">
      <section className="kb-card min-w-0">
        <div className="flex items-center justify-between gap-3 border-b border-[#29302a] px-4 py-4 sm:px-5"><div><p className="kb-kicker">Match detail</p><h2 className="mt-1 text-base font-extrabold text-white">{innings?.teamName ?? 'Scorecard'}</h2></div><button onClick={onOpenPredictions} className="kb-button-secondary px-3 py-2 text-[10px]"><Radio className="h-3.5 w-3.5 text-[#c8f36c]" />Predict next over</button></div>
        <div className="kb-scroll-row overflow-x-auto">
          {innings ? <table className="kb-table min-w-[640px]"><thead><tr><th className="!text-left">Batter</th><th className="!text-left">Status</th><th>R</th><th>B</th><th>4s</th><th>6s</th><th>SR</th></tr></thead><tbody>{innings.batters.map(batter => <tr key={batter.id}>
            <td className="!text-left font-bold text-[#e9eee8]">{batter.name}</td><td className="!text-left text-[10px] uppercase tracking-wide text-[#aeb8aa]">{batter.status === 'striker' ? <span className="font-bold text-[#c8f36c]">On strike</span> : batter.status === 'non_striker' ? 'Non-striker' : batter.status === 'dismissed' ? <span>{batter.dismissalType?.replaceAll('_', ' ') ?? 'Dismissed'}{batter.dismissedBy ? ` · ${batter.dismissedBy}` : ''}</span> : 'Yet to bat'}</td><td className="font-bold text-white">{batter.runs}</td><td className="text-[#abb5aa]">{batter.balls}</td><td className="text-[#abb5aa]">{batter.fours}</td><td className="text-[#abb5aa]">{batter.sixes}</td><td className="font-bold text-[#c8f36c]">{batter.strikeRate.toFixed(1)}</td>
          </tr>)}</tbody></table> : <div className="px-5 py-8 text-sm text-[#98a397]">{detailLoading ? 'Loading scorecard…' : 'The current innings scorecard is not available.'}</div>}
        </div>
        <div className="grid gap-4 border-t border-[#29302a] p-4 sm:grid-cols-2 sm:px-5">
          <div className="border-l-2 border-[#c8f36c] pl-3"><span className="kb-kicker">Current bowler</span>{innings?.bowlers[0] ? <><div className="mt-1 text-sm font-bold text-white">{innings.bowlers[0].name}</div><div className="mt-1 font-mono text-[11px] text-[#9da99b] kb-tabular">{innings.bowlers[0].overs} ov <span className="px-1 text-[#586259]">·</span> {innings.bowlers[0].runs} runs <span className="px-1 text-[#586259]">·</span> {innings.bowlers[0].wickets} wkts</div></> : <p className="mt-1 text-xs text-[#879284]">Bowling figures unavailable.</p>}</div>
          <div className="border-l-2 border-[#3e4b3a] pl-3"><span className="kb-kicker">Partnership</span><p className="mt-1 text-xs leading-5 text-[#a3ada2]">Current partnership figures are not returned by the match detail API.</p></div>
        </div>
      </section>

      <aside className="kb-card flex min-w-0 flex-col">
        <div className="border-b border-[#29302a] px-4 py-4"><p className="kb-kicker">Match pulse</p><h2 className="mt-1 text-base font-extrabold text-white">Situation & stats</h2></div>
        <p className="px-4 py-4 text-sm leading-6 text-[#c2cbc0]">{match.currentSituation}</p>
        <div className="grid grid-cols-2 gap-px border-y border-[#29302a] bg-[#29302a]">
          <div className="bg-[#0d110f] p-3"><span className="kb-kicker !text-[9px]">Run rate</span><span className="mt-1 block font-mono text-lg font-black text-white kb-tabular">{innings ? match.runRate.toFixed(2) : '—'}</span></div>
          <div className="bg-[#0d110f] p-3"><span className="kb-kicker !text-[9px]">Legal balls</span><span className="mt-1 block font-mono text-lg font-black text-white kb-tabular">{innings ? innings.score.overs : '—'}</span></div>
        </div>
        <div className="flex-1 space-y-3 p-4 text-xs text-[#a2ada1]">
          <div className="flex items-start gap-2"><Target className="mt-0.5 h-4 w-4 shrink-0 text-[#c8f36c]" /><span>{innings?.target ? `Target ${innings.target}${match.requiredRunRate === undefined ? '.' : ` · ${match.requiredRunRate.toFixed(2)} required per over.`}` : 'No chase target is present in the current innings response.'}</span></div>
          <div className="flex items-start gap-2"><CircleDot className="mt-0.5 h-4 w-4 shrink-0 text-[#c8f36c]" /><span>Player names are unavailable in the current feed; numbered batter and bowler labels are used in the scorecard.</span></div>
        </div>
      </aside>
    </div>

    <section>
      <div className="kb-scroll-row mb-3 flex gap-1 overflow-x-auto border-b border-[#303831]" role="tablist" aria-label="Match information">
        {([['commentary', 'Live commentary', MessageSquareText], ['scorecard', 'Scorecard', FileText], ['stats', 'Statistics', BarChart3]] as const).map(([key, label, Icon]) => <button key={key} id={`match-tab-${key}`} role="tab" tabIndex={tab === key ? 0 : -1} aria-selected={tab === key} onClick={() => setTab(key)} onKeyDown={event => {
          const tabButtons = [...(event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? [])];
          const currentIndex = tabButtons.indexOf(event.currentTarget);
          const nextIndex = event.key === 'ArrowRight' ? (currentIndex + 1) % tabButtons.length : event.key === 'ArrowLeft' ? (currentIndex - 1 + tabButtons.length) % tabButtons.length : event.key === 'Home' ? 0 : event.key === 'End' ? tabButtons.length - 1 : currentIndex;
          if (nextIndex !== currentIndex) { event.preventDefault(); tabButtons[nextIndex]?.focus(); tabButtons[nextIndex]?.click(); }
        }} className={`flex shrink-0 items-center gap-2 border-b-2 px-3 py-3 text-xs font-bold ${tab === key ? 'border-[#c8f36c] text-white' : 'border-transparent text-[#8d988e] hover:text-white'}`}><Icon className={`h-4 w-4 ${tab === key ? 'text-[#c8f36c]' : ''}`} />{label}</button>)}
        {!cycleId && <button onClick={onOpenPredictions} className="ml-auto flex shrink-0 items-center gap-2 px-3 py-3 text-xs font-bold text-[#c8f36c]">Over predictor <ArrowRight className="h-3.5 w-3.5" /></button>}
      </div>
      {tab === 'commentary' && <div id="match-panel-commentary" role="tabpanel" aria-labelledby="match-tab-commentary" tabIndex={0} className="space-y-2">
        {feed.length === 0 && <div className="kb-empty px-4 py-7 text-center text-sm">No persisted deliveries are available.</div>}
        {feed.map(([seq, item]) => <article key={seq} className="kb-card flex items-start gap-3 px-4 py-3 sm:gap-4 sm:px-5"><span className={`grid h-10 w-10 shrink-0 place-items-center border font-mono text-sm font-black ${item.isWicket ? 'border-[#a54d48] bg-[#48221f] text-[#ffb9ad]' : 'border-[#39423a] bg-[#171c18] text-white'}`}>{item.result}</span><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] font-bold uppercase tracking-wider text-[#c8f36c]"><span>Over {item.overNumber}</span><span className="text-[#566056]">·</span><span>Ball sequence {seq}</span>{item.isWicket && <span className="text-[#ff9e94]">· WICKET</span>}</div><p className="mt-1 text-sm text-[#dce3db]">{item.commentary}</p></div></article>)}
        {commentary.filter(item => item.match_id === initialMatch.id).slice(-5).reverse().map(item => <article key={item.commentary_id} className="border border-[#384631] bg-[#131a12] px-4 py-3 sm:px-5"><div className="flex items-center gap-2 text-[10px] font-extrabold uppercase tracking-wider text-[#c8f36c]"><Sparkles className="h-3.5 w-3.5" />AI commentary <span className="font-medium normal-case tracking-normal text-[#9aa59c]">{item.provider}</span></div><p className="mt-1 text-sm leading-5 text-[#dce3db]">{item.content}</p></article>)}
      </div>}
      {tab === 'scorecard' && <div id="match-panel-scorecard" role="tabpanel" aria-labelledby="match-tab-scorecard" tabIndex={0} className="kb-card min-w-0 space-y-7 p-4 sm:p-5">{(cycle?.innings ?? (innings ? [innings] : [])).length ? (cycle?.innings ?? (innings ? [innings] : [])).map(scoreInnings => <section key={scoreInnings.id} className="space-y-4" aria-labelledby={`innings-score-${scoreInnings.id}`}>
        <div><p className="kb-kicker">Innings {scoreInnings.inningsNumber} · {scoreInnings.status === 'in_progress' ? 'In progress' : 'Completed'}</p><h2 id={`innings-score-${scoreInnings.id}`} className="mt-1 text-sm font-extrabold text-white">{scoreInnings.teamName} · {scoreInnings.score.runs}/{scoreInnings.score.wickets} ({scoreInnings.score.overs} overs){scoreInnings.target ? ` · Target ${scoreInnings.target}` : ''}</h2></div>
        <div className="kb-scroll-row overflow-x-auto"><table className="kb-table min-w-[640px]"><caption className="sr-only">Batting scorecard for {scoreInnings.teamName}</caption><thead><tr><th className="!text-left">Batter</th><th className="!text-left">Status</th><th>R</th><th>B</th><th>4s</th><th>6s</th><th>SR</th></tr></thead><tbody>{scoreInnings.batters.map(batter => <tr key={batter.id}><td className="!text-left font-bold text-[#e9eee8]">{batter.name}</td><td className="!text-left text-[10px] uppercase tracking-wide text-[#aeb8aa]">{batter.status === 'striker' ? <span className="font-bold text-[#c8f36c]">On strike</span> : batter.status === 'non_striker' ? 'Non-striker' : batter.status === 'dismissed' ? <span>{batter.dismissalType?.replaceAll('_', ' ') ?? 'Dismissed'}{batter.dismissedBy ? ` · ${batter.dismissedBy}` : ''}</span> : 'Yet to bat'}</td><td className="font-bold text-white">{batter.runs}</td><td>{batter.balls}</td><td>{batter.fours}</td><td>{batter.sixes}</td><td className="font-bold text-[#c8f36c]">{batter.strikeRate.toFixed(1)}</td></tr>)}</tbody></table></div>
        <div className="kb-scroll-row overflow-x-auto"><table className="kb-table min-w-[420px]"><caption className="sr-only">Bowling figures for {scoreInnings.teamName}</caption><thead><tr><th className="!text-left">Bowler</th><th>O</th><th>R</th><th>W</th><th>ECON</th></tr></thead><tbody>{scoreInnings.bowlers.map(bowler => <tr key={bowler.id}><td className="!text-left font-bold text-[#e9eee8]">{bowler.name}{scoreInnings.bowlers[0]?.id === bowler.id ? <span className="ml-2 text-[9px] font-bold uppercase tracking-wider text-[#c8f36c]">Current</span> : null}</td><td>{bowler.overs}</td><td>{bowler.runs}</td><td>{bowler.wickets}</td><td className="font-bold text-[#c8f36c]">{bowler.economy.toFixed(1)}</td></tr>)}</tbody></table></div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-[#29302a] pt-3 text-[10px] text-[#a2ada1]"><strong className="text-white">Extras</strong><span>Wides {scoreInnings.extras?.wides ?? '—'}</span><span>No balls {scoreInnings.extras?.noBalls ?? '—'}</span><span>Byes {scoreInnings.extras?.byes ?? '—'}</span><span>Leg byes {scoreInnings.extras?.legByes ?? '—'}</span></div>
      </section>) : <p className="text-sm text-[#a3ada2]">No scorecard is available.</p>}<p className="text-[10px] text-[#7f8b7f]">Player names are not supplied by the current API, so stable numbered labels identify batting and bowling records.</p></div>}
      {tab === 'stats' && <div id="match-panel-stats" role="tabpanel" aria-labelledby="match-tab-stats" tabIndex={0} className="grid gap-2 sm:grid-cols-3"><div className="kb-card p-4"><span className="kb-kicker">Run rate</span><span className="mt-2 block font-mono text-2xl font-black text-white kb-tabular">{innings ? match.runRate.toFixed(2) : '—'}</span></div><div className="kb-card p-4"><span className="kb-kicker">Target</span><span className="mt-2 block font-mono text-2xl font-black text-white kb-tabular">{innings?.target ?? '—'}</span></div><div className="kb-card p-4"><span className="kb-kicker">Required rate</span><span className="mt-2 block font-mono text-2xl font-black text-white kb-tabular">{match.requiredRunRate === undefined ? '—' : match.requiredRunRate.toFixed(2)}</span></div></div>}
    </section>
    {completionOpen && cycle && <div className="fixed inset-0 z-[100] grid place-items-center overflow-y-auto bg-black/75 p-4" onMouseDown={event => { if (event.target === event.currentTarget) setCompletionOpen(false); }}>
      <div ref={modalRef} role="dialog" aria-modal="true" aria-labelledby="match-completed-title" aria-describedby="match-completed-result" tabIndex={-1} className="kb-result-enter w-full max-w-lg border border-[#657b43] bg-[#111613] p-5 shadow-2xl sm:p-7">
        <p className="kb-kicker text-[#c8f36c]">Krikbuzz · final whistle</p><h2 id="match-completed-title" className="mt-2 text-2xl font-black uppercase tracking-tight text-white sm:text-3xl">Match completed</h2>
        <p id="match-completed-result" className="mt-3 text-sm leading-6 text-[#d9e1d7]">{cycle.result || 'Match finished. The final result is unavailable.'}</p>
        <div className="mt-5 grid gap-2 sm:grid-cols-2">{resultScores.map(score => <div key={score.id} className="border border-[#2c382b] bg-[#0b0f0d] p-3"><span className="block text-xs font-bold text-[#b9c4b7]">{score.teamName}</span><strong className="mt-1 block font-mono text-xl text-white kb-tabular">{score.score.runs}/{score.score.wickets}</strong><span className="text-[10px] text-[#8e9a8d]">{score.score.overs} overs</span></div>)}</div>
        <div className="mt-6 flex flex-wrap justify-end gap-2"><button onClick={() => { setCompletionOpen(false); setTab('scorecard'); }} className="kb-button-secondary px-4 py-2.5 text-xs">View final scorecard</button><button autoFocus onClick={() => setCompletionOpen(false)} className="kb-button-primary px-4 py-2.5 text-xs">Dismiss</button></div>
      </div>
    </div>}
  </div>;
};
