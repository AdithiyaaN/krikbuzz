import React, { useState } from 'react';
import { Match } from '../types';
import { Radio, Calendar, CheckCircle2, ChevronRight, TrendingUp } from 'lucide-react';

interface HomeViewProps {
  matches: Match[];
  onSelectMatch: (matchId: string) => void;
  setCurrentTab: (tab: string) => void;
}

export const HomeView: React.FC<HomeViewProps> = ({ matches, onSelectMatch, setCurrentTab }) => {
  const [filter, setFilter] = useState<'all' | 'live' | 'upcoming' | 'completed'>('all');

  const liveMatch = matches.find(m => m.status === 'live');
  const filteredMatches = matches.filter(m => {
    if (filter === 'all') return true;
    return m.status === filter;
  });

  return (
    <div className="space-y-8 pb-16">
      {/* Hero Live Match Feature */}
      {liveMatch && (
        <div className="relative overflow-hidden rounded-3xl bg-gradient-to-r from-[#151E27] via-[#1a2632] to-[#151E27] border border-[#25313D] p-6 lg:p-8 shadow-2xl">
          <div className="absolute top-0 right-0 w-96 h-96 bg-[#B8F34A]/5 rounded-full blur-3xl pointer-events-none"></div>
          
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6 relative z-10">
            <div className="space-y-3">
              <div className="flex items-center gap-3">
                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-red-500/10 border border-red-500/30 text-red-400 text-xs font-bold uppercase tracking-wider animate-pulse">
                  <span className="w-2 h-2 rounded-full bg-red-500 animate-ping"></span>
                  LIVE MATCH
                </span>
                {liveMatch.tournament && <span className="text-xs text-[#8995A3] font-medium">{liveMatch.tournament}</span>}
                <span className="text-xs text-[#8995A3] font-medium">• {liveMatch.matchTitle}</span>
              </div>

              <div className="space-y-2 pt-2">
                <div className="flex items-center justify-between sm:justify-start gap-8">
                  <div className="flex items-center gap-3">
                    <div className={`w-10 h-10 rounded-xl ${liveMatch.teamA.logoBg} flex items-center justify-center font-bold text-white text-sm shadow-md`}>
                      {liveMatch.teamA.shortName}
                    </div>
                    <span className="text-lg font-bold text-[#F5F7FA]">{liveMatch.teamA.name}</span>
                  </div>
                  <span className="text-xl font-extrabold text-[#B8F34A] tabular-nums">{liveMatch.teamA.score}</span>
                </div>

                <div className="flex items-center justify-between sm:justify-start gap-8">
                  <div className="flex items-center gap-3">
                    <div className={`w-10 h-10 rounded-xl ${liveMatch.teamB.logoBg} flex items-center justify-center font-bold text-white text-sm shadow-md`}>
                      {liveMatch.teamB.shortName}
                    </div>
                    <span className="text-lg font-bold text-[#F5F7FA]">{liveMatch.teamB.name}</span>
                  </div>
                  <span className="text-xl font-extrabold text-[#8995A3] tabular-nums">{liveMatch.teamB.score}</span>
                </div>
              </div>

              <p className="text-sm text-[#8995A3] pt-1 max-w-xl">
                {liveMatch.currentSituation}
              </p>
              {liveMatch.currentScore && <p className="text-sm font-semibold text-[#F5F7FA]">Current innings: {liveMatch.currentScore}</p>}
            </div>

            <div className="flex flex-col sm:flex-row lg:flex-col gap-3 justify-center">
              <button
                onClick={() => {
                  onSelectMatch(liveMatch.id);
                  setCurrentTab('match-centre');
                }}
                className="flex items-center justify-center gap-2 bg-[#B8F34A] hover:bg-[#a3db3a] text-[#090D12] font-extrabold px-6 py-3.5 rounded-2xl text-sm transition-all shadow-lg shadow-[#B8F34A]/20 active:scale-95 group"
              >
                <span>View Match Centre</span>
                <ChevronRight className="w-4 h-4 group-hover:translate-x-1 transition-transform" />
              </button>

              <button
                onClick={() => setCurrentTab('predictions')}
                className="flex items-center justify-center gap-2 bg-[#111820] hover:bg-[#1f2c38] text-[#F5F7FA] border border-[#25313D] font-semibold px-6 py-3 rounded-2xl text-sm transition-all"
              >
                <TrendingUp className="w-4 h-4 text-[#B8F34A]" />
                <span>Play Over Predictor</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Match Listings Section */}
      <div className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h2 className="text-2xl font-black text-[#F5F7FA] tracking-tight">Match Schedule & Scores</h2>
            <p className="text-sm text-[#8995A3]">Explore all live, upcoming and recently completed fixtures</p>
          </div>

          {/* Interactive filter tabs */}
          <div className="flex items-center gap-1 bg-[#151E27] p-1 rounded-xl border border-[#25313D] self-start sm:self-auto">
            <button
              onClick={() => setFilter('all')}
              className={`px-3.5 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                filter === 'all' ? 'bg-[#B8F34A] text-[#090D12]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
              }`}
            >
              All Matches
            </button>
            <button
              onClick={() => setFilter('live')}
              className={`px-3.5 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                filter === 'live' ? 'bg-[#B8F34A] text-[#090D12]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
              }`}
            >
              Live
            </button>
            <button
              onClick={() => setFilter('upcoming')}
              className={`px-3.5 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                filter === 'upcoming' ? 'bg-[#B8F34A] text-[#090D12]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
              }`}
            >
              Upcoming
            </button>
            <button
              onClick={() => setFilter('completed')}
              className={`px-3.5 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                filter === 'completed' ? 'bg-[#B8F34A] text-[#090D12]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
              }`}
            >
              Completed
            </button>
          </div>
        </div>

        {/* Matches Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {filteredMatches.map(match => (
            <div
              key={match.id}
              onClick={() => {
                onSelectMatch(match.id);
                setCurrentTab('match-centre');
              }}
              className="bg-[#151E27] hover:bg-[#1a2632] border border-[#25313D] hover:border-[#B8F34A]/40 rounded-2xl p-5 cursor-pointer transition-all group shadow-md"
            >
              <div className="flex items-center justify-between pb-3 border-b border-[#25313D] mb-4">
                <div className="flex items-center gap-2">
                  {match.tournament && <span className="text-xs font-medium text-[#8995A3]">{match.tournament}</span>}
                  <span aria-hidden="true" className="text-[#8995A3]">·</span>
                  <span className="text-xs font-medium text-[#8995A3]">{match.matchTitle}</span>
                </div>

                {match.status === 'live' && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-red-500/10 border border-red-500/30 text-red-400 text-[10px] font-bold uppercase tracking-wider animate-pulse">
                    <span className="w-1.5 h-1.5 rounded-full bg-red-500 animate-ping"></span>
                    LIVE
                  </span>
                )}
                {match.status === 'upcoming' && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-400 text-[10px] font-bold uppercase tracking-wider">
                    <Calendar className="w-3 h-3" />
                    UPCOMING
                  </span>
                )}
                {match.status === 'completed' && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-[10px] font-bold uppercase tracking-wider">
                    <CheckCircle2 className="w-3 h-3" />
                    RESULT
                  </span>
                )}
              </div>

              {/* Team Scores */}
              <div className="space-y-2.5 mb-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <div className={`w-8 h-8 rounded-lg ${match.teamA.logoBg} flex items-center justify-center font-bold text-white text-xs`}>
                      {match.teamA.shortName}
                    </div>
                    <span className="font-semibold text-[#F5F7FA] text-sm">{match.teamA.name}</span>
                  </div>
                  <span className="font-bold text-[#F5F7FA] tabular-nums text-sm">{match.teamA.score}</span>
                </div>

                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <div className={`w-8 h-8 rounded-lg ${match.teamB.logoBg} flex items-center justify-center font-bold text-white text-xs`}>
                      {match.teamB.shortName}
                    </div>
                    <span className="font-semibold text-[#F5F7FA] text-sm">{match.teamB.name}</span>
                  </div>
                  <span className="font-bold text-[#8995A3] tabular-nums text-sm">{match.teamB.score}</span>
                </div>
              </div>

              {/* Match situation / Venue */}
              <div className="pt-3 border-t border-[#25313D] flex items-center justify-between text-xs">
                <span className="text-[#8995A3] truncate pr-2">{match.currentSituation}</span>
                <span className="text-[#B8F34A] font-medium flex items-center gap-1 shrink-0 group-hover:translate-x-1 transition-transform">
                  Match Centre <ChevronRight className="w-3.5 h-3.5" />
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
