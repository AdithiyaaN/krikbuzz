import React, { useMemo, useState } from 'react';
import { ArrowUpRight, CalendarDays, ChevronRight, MapPin, Radio, Trophy } from 'lucide-react';
import type { Match } from '../types';
import { useAuth } from '../auth/AuthContext';
import { useLiveFeed } from '../live/LiveFeedContext';

interface HomeViewProps {
  matches: Match[];
  onSelectMatch: (matchId: string) => void;
  setCurrentTab: (tab: string) => void;
}

type MatchFilter = 'all' | 'live' | 'upcoming' | 'completed';

export const HomeView: React.FC<HomeViewProps> = ({ matches, onSelectMatch, setCurrentTab }) => {
  const { user, loading: authLoading } = useAuth();
  const { connectionStatus } = useLiveFeed();
  const [filter, setFilter] = useState<MatchFilter>('all');
  const liveMatch = matches.find(match => match.status === 'live');
  const filtered = useMemo(() => matches.filter(match => filter === 'all' || match.status === filter), [filter, matches]);
  const feedLabel = authLoading ? 'Restoring your session' : !user ? 'Sign in for live ball updates' : connectionStatus === 'connected' ? 'Live feed connected' : connectionStatus === 'connecting' ? 'Connecting to live feed' : connectionStatus === 'reconnecting' ? 'Reconnecting · replay enabled' : 'Live feed offline';

  return <div className="space-y-8 pb-10">
    {liveMatch && <section className="relative overflow-hidden border border-[#384333] bg-[#131a14]">
      <div className="pointer-events-none absolute inset-y-0 right-0 w-[48%] opacity-[.12]" aria-hidden="true" style={{ backgroundImage: 'repeating-linear-gradient(116deg, transparent 0, transparent 25px, #b4da7a 26px, transparent 27px)' }} />
      <div className="relative grid gap-6 p-5 sm:p-7 lg:grid-cols-[1.25fr_.75fr] lg:items-center lg:p-9">
        <div>
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <span className="kb-pill kb-pill-live"><span className="kb-live-dot" />LIVE MATCH</span>
            <span className="kb-kicker">{liveMatch.tournament || 'Krikbuzz match centre'}</span>
          </div>
          <p className="mb-4 flex items-center gap-2 text-[10px] font-bold text-[#aeb9aa]" aria-live="polite"><span className={`h-1.5 w-1.5 rounded-full ${user && connectionStatus === 'connected' ? 'bg-[#c8f36c]' : 'bg-[#8a9588]'}`} />{feedLabel}</p>
          <div className="flex items-center gap-3 sm:gap-5">
            {[liveMatch.teamA, liveMatch.teamB].map((team, index) => <React.Fragment key={team.id}>
              {index === 1 && <span className="font-serif text-xl italic text-[#657164]">v</span>}
              <div className="flex min-w-0 items-center gap-3">
                <span className={`grid h-11 w-11 shrink-0 place-items-center border border-white/10 ${team.logoBg} text-xs font-black tracking-wide text-white`}>{team.shortName}</span>
                <span className="min-w-0"><span className="block truncate text-[13px] font-bold text-[#e7ece3] sm:text-base">{team.name}</span><span className="mt-1 block text-[9px] font-bold uppercase tracking-[.12em] text-[#879284]">{index === 0 ? 'HOME' : 'AWAY'}</span></span>
              </div>
            </React.Fragment>)}
          </div>
          <p className="mt-5 max-w-2xl text-sm leading-6 text-[#a8b1a6]">{liveMatch.currentSituation}</p>
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px] text-[#879284]">
            <span className="inline-flex items-center gap-1.5"><MapPin className="h-3.5 w-3.5" />{liveMatch.venue || 'Venue unavailable'}</span>
            <span>Match {liveMatch.slug.toUpperCase()}</span>
          </div>
        </div>
        <div className="flex flex-col gap-4 border-t border-[#303b2c] pt-5 lg:border-l lg:border-t-0 lg:pl-8 lg:pt-0">
          <span className="kb-kicker">CURRENT INNINGS</span>
          <div className="font-mono text-[clamp(2.4rem,6vw,4.4rem)] font-black leading-none tracking-[-.08em] text-white kb-tabular">{liveMatch.currentScore?.split(' (')[0] ?? '—'}</div>
          {liveMatch.currentScore && <span className="text-[12px] font-semibold text-[#aeb8ac]">{liveMatch.currentScore.includes('(') ? liveMatch.currentScore.split(' (')[1]?.replace(')', '') : 'Score from persisted match data'}</span>}
          <div className="mt-1 flex flex-wrap gap-2">
            <button onClick={() => { onSelectMatch(liveMatch.id); setCurrentTab('match-centre'); }} className="kb-button-primary px-4 py-3 text-xs">Open match centre <ArrowUpRight className="h-4 w-4" /></button>
            <button onClick={() => setCurrentTab('predictions')} className="kb-button-secondary px-4 py-3 text-xs"><Radio className="h-4 w-4 text-[#c8f36c]" />Predict an over</button>
          </div>
        </div>
      </div>
    </section>}

    <section aria-labelledby="fixtures-heading">
      <div className="kb-page-header">
        <div><p className="kb-kicker">Around the grounds</p><h1 id="fixtures-heading" className="kb-title mt-2">Scores & fixtures</h1><p className="mt-2 text-sm text-[#929c93]">Live match information from the Krikbuzz score engine.</p></div>
        <div className="flex items-center gap-1 border border-[#29302a] bg-[#0d110f] p-1" role="group" aria-label="Filter matches">
          {(['all', 'live', 'upcoming', 'completed'] as const).map(value => <button key={value} onClick={() => setFilter(value)} aria-pressed={filter === value} className={`px-2.5 py-2 text-[10px] font-extrabold uppercase tracking-[.07em] sm:px-3 ${filter === value ? 'bg-[#c8f36c] text-[#0b100b]' : 'text-[#8e988f] hover:text-white'}`}>{value}</button>)}
        </div>
      </div>

      {filtered.length === 0 ? <div className="kb-empty px-5 py-8 text-center text-sm">No {filter === 'all' ? '' : `${filter} `}matches are available.</div> : <div className="grid gap-3 lg:grid-cols-2">
        {filtered.map(match => <button key={match.id} onClick={() => { onSelectMatch(match.id); setCurrentTab('match-centre'); }} className="kb-card group min-w-0 p-4 text-left transition-colors hover:border-[#65745b] sm:p-5">
          <div className="mb-4 flex items-center justify-between gap-2 border-b border-[#252c28] pb-3">
            <span className="kb-kicker truncate">{match.tournament || 'Krikbuzz'} <span className="px-1 text-[#586259]">/</span> {match.matchTitle}</span>
            <span className={`kb-pill shrink-0 ${match.status === 'live' ? 'kb-pill-live' : ''}`}>{match.status === 'live' ? <><span className="kb-live-dot" />LIVE</> : match.status}</span>
          </div>
          <div className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-3">
            {[match.teamA, match.teamB].map(team => <React.Fragment key={team.id}>
              <span className="flex min-w-0 items-center gap-3"><span className={`grid h-9 w-9 shrink-0 place-items-center ${team.logoBg} text-[10px] font-black text-white`}>{team.shortName}</span><span className="truncate text-sm font-bold text-[#e5ebe3]">{team.name}</span></span>
              <span className="font-mono text-right text-sm font-bold text-white kb-tabular">{team.score}</span>
            </React.Fragment>)}
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#252c28] pt-3 text-[11px]">
            <span className="min-w-0 truncate text-[#929c93]">{match.currentScore ? `Current innings · ${match.currentScore}` : match.currentSituation}</span>
            <span className="flex shrink-0 items-center gap-1 text-[#c8f36c]">Centre <ChevronRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" /></span>
          </div>
          {match.status === 'upcoming' && <div className="mt-3 flex items-center gap-1.5 text-[10px] text-[#89948b]"><CalendarDays className="h-3 w-3" />{match.date}</div>}
        </button>)}
      </div>}
      <div className="mt-4 flex items-center gap-2 text-[10px] text-[#738075]"><Trophy className="h-3.5 w-3.5" />Scores and fixture details are supplied by the match API.</div>
    </section>
  </div>;
};
