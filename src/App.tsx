import React, { useEffect, useState } from 'react';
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
import { mapMatchSummary } from './api/mappers';
import type { Match } from './types';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { LiveFeedProvider } from './live/LiveFeedContext';

function AppContent() {
  const { user, accessToken, loading: authLoading, logout } = useAuth();
  const [currentTab, setCurrentTab] = useState('home');
  const [activeMatchId, setActiveMatchId] = useState('demo');
  const [matches, setMatches] = useState<Match[]>([]);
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

  const activeMatch = matches.find(match => match.id === activeMatchId) ?? matches[0];

  return <LiveFeedProvider matchId={activeMatch?.id ?? null} token={accessToken}>
    <div className="min-h-screen bg-[#090c0d] pb-20 text-[#f3f5f1] antialiased xl:pb-0">
      <Navbar currentTab={currentTab} setCurrentTab={setCurrentTab} isLoggedIn={!!user} authLoading={authLoading} onOpenAuth={() => setIsAuthOpen(true)} username={user?.username} />
      <main className="kb-page min-h-[calc(100vh-70px)] py-5 sm:py-7">
        {loading && <div className="kb-card animate-pulse px-5 py-10 text-sm text-[#9aa59c]">Connecting to the score service…</div>}
        {!loading && error && <div role="alert" className="kb-alert flex flex-col items-start gap-3 px-5 py-5 sm:flex-row sm:items-center sm:justify-between"><span className="text-sm">{error}</span><button className="kb-button-secondary px-3 py-2 text-xs" onClick={() => location.reload()}>Retry connection</button></div>}
        {!loading && !error && matches.length === 0 && <div className="kb-empty px-5 py-10 text-center"><h1 className="text-lg font-extrabold text-white">No matches available</h1><p className="mt-2 text-sm">The API returned an empty match list.</p></div>}
        {!loading && !error && currentTab === 'home' && <HomeView matches={matches} onSelectMatch={id => { setActiveMatchId(id); setCurrentTab('match-centre'); }} setCurrentTab={setCurrentTab} />}
        {!loading && !error && activeMatch && currentTab === 'match-centre' && <MatchCentre match={activeMatch} onOpenPredictions={() => setCurrentTab('predictions')} onOpenAuth={() => setIsAuthOpen(true)} />}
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
