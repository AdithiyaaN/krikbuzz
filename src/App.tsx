import React, { useCallback, useEffect, useState } from 'react';
import { Navbar } from './components/Navbar';
import { MobileNav } from './components/MobileNav';
import { HomeView } from './components/HomeView';
import { MatchCentre } from './components/MatchCentre';
import { PredictionsView } from './components/PredictionsView';
import { LeaderboardView } from './components/LeaderboardView';
import { ChatView } from './components/ChatView';
import { AiAnalystView } from './components/AiAnalystView';
import { AuthModal } from './components/AuthModal';
import { ProfileView } from './components/ProfileView';
import { api } from './api/client';
import { mapCompletedMatchCycles, mapMatchSummary } from './api/mappers';
import type { CompletedMatchCycle, Match } from './types';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { LiveFeedProvider } from './live/LiveFeedContext';

function AppContent() {
  const { user, accessToken, loading: authLoading, logout } = useAuth();
  const [currentTab, setCurrentTab] = useState('home');
  const [activeMatchId, setActiveMatchId] = useState('demo');
  const [activeCycleId, setActiveCycleId] = useState<string | null>(null);
  const [matches, setMatches] = useState<Match[]>([]);
  const [completedCycles, setCompletedCycles] = useState<CompletedMatchCycle[]>([]);
  const [completedTotal, setCompletedTotal] = useState(0);
  const [completedOffset, setCompletedOffset] = useState(0);
  const [completedHasMore, setCompletedHasMore] = useState(false);
  const [completedLoading, setCompletedLoading] = useState(true);
  const [completedError, setCompletedError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isAuthOpen, setIsAuthOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    api.matches().then(rows => {
      if (!alive) return;
      const mapped = rows.map(mapMatchSummary);
      setMatches(mapped);
      setActiveMatchId(mapped.find(match => match.slug === 'demo')?.id ?? mapped[0]?.id ?? 'demo');
      setError(null);
    }).catch(reason => alive && setError(reason instanceof Error ? reason.message : 'Unable to load matches.'))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, []);

  const loadCompletedCycles = useCallback(async (offset: number, append: boolean) => {
    setCompletedLoading(true);
    setCompletedError(null);
    try {
      const page = mapCompletedMatchCycles(await api.completedMatchCycles(20, offset));
      setCompletedCycles(current => {
        const items = append ? [...current, ...page.cycles] : page.cycles;
        return [...new Map(items.map(item => [item.id, item])).values()];
      });
      setCompletedTotal(page.total);
      setCompletedOffset(offset);
      setCompletedHasMore(page.hasMore);
    } catch (reason) {
      setCompletedError(reason instanceof Error ? reason.message : 'Unable to load completed matches.');
    } finally {
      setCompletedLoading(false);
    }
  }, []);

  useEffect(() => { void loadCompletedCycles(0, false); }, [loadCompletedCycles]);

  const activeMatch = matches.find(match => match.id === activeMatchId) ?? matches[0];

  return <LiveFeedProvider matchId={activeMatch?.id ?? null} token={accessToken}>
    <div className="min-h-screen bg-[#090c0d] pb-20 text-[#f3f5f1] antialiased xl:pb-0">
      <Navbar currentTab={currentTab} setCurrentTab={setCurrentTab} isLoggedIn={!!user} authLoading={authLoading} onOpenAuth={() => setIsAuthOpen(true)} username={user?.username} />
      <main className="kb-page min-h-[calc(100vh-70px)] py-5 sm:py-7">
        {loading && <div className="kb-card animate-pulse px-5 py-10 text-sm text-[#9aa59c]">Connecting to the score service…</div>}
        {!loading && error && <div role="alert" className="kb-alert flex flex-col items-start gap-3 px-5 py-5 sm:flex-row sm:items-center sm:justify-between"><span className="text-sm">{error}</span><button className="kb-button-secondary px-3 py-2 text-xs" onClick={() => location.reload()}>Retry connection</button></div>}
        {!loading && !error && matches.length === 0 && <div className="kb-empty px-5 py-10 text-center"><h1 className="text-lg font-extrabold text-white">No matches available</h1><p className="mt-2 text-sm">The API returned an empty match list.</p></div>}
        {!loading && !error && currentTab === 'home' && <HomeView matches={matches} completedCycles={completedCycles} completedTotal={completedTotal} completedLoading={completedLoading} completedError={completedError} completedHasMore={completedHasMore} onRetryCompleted={() => { void loadCompletedCycles(0, false); }} onLoadMoreCompleted={() => { void loadCompletedCycles(completedOffset + 20, true); }} onSelectMatch={(id, cycleId) => { setActiveMatchId(id); setActiveCycleId(cycleId ?? null); setCurrentTab('match-centre'); }} setCurrentTab={setCurrentTab} />}
        {!loading && !error && activeMatch && currentTab === 'match-centre' && <MatchCentre match={activeMatch} cycleId={activeCycleId ?? undefined} onOpenPredictions={() => setCurrentTab('predictions')} onOpenAuth={() => setIsAuthOpen(true)} />}
        {!loading && !error && activeMatch && currentTab === 'predictions' && <PredictionsView match={activeMatch} onOpenAuth={() => setIsAuthOpen(true)} />}
        {currentTab === 'leaderboard' && <LeaderboardView />}
        {!loading && !error && activeMatch && currentTab === 'chat' && <ChatView matchId={activeMatch.id} onOpenAuth={() => setIsAuthOpen(true)} />}
        {!loading && !error && activeMatch && currentTab === 'ai-analyst' && <AiAnalystView matchId={activeMatch.id} onOpenAuth={() => setIsAuthOpen(true)} />}
        {currentTab === 'profile' && user && <ProfileView user={user} onLogout={() => { void logout(); setCurrentTab('home'); }} />}
      </main>
      <MobileNav currentTab={currentTab} setCurrentTab={setCurrentTab} />
      <AuthModal isOpen={isAuthOpen} onClose={() => setIsAuthOpen(false)} onLoginSuccess={() => setIsAuthOpen(false)} />
    </div>
  </LiveFeedProvider>;
}

export default function App() {
  return <AuthProvider><AppContent /></AuthProvider>;
}
