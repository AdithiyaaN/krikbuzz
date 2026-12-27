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
  const { user, accessToken, logout } = useAuth();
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
    <div className="min-h-screen bg-[#090D12] text-[#F5F7FA] font-sans antialiased selection:bg-[#B8F34A] selection:text-[#090D12]">
      <Navbar currentTab={currentTab} setCurrentTab={setCurrentTab} activeLiveMatchId={activeMatch?.id ?? 'demo'} onSelectMatch={setActiveMatchId} isLoggedIn={!!user} onOpenAuth={() => setIsAuthOpen(true)} username={user?.username} />
      <main className="max-w-7xl mx-auto px-4 lg:px-8 pt-6 pb-24">
        {loading && <div className="rounded-2xl bg-[#151E27] border border-[#25313D] p-6 text-[#8995A3]">Loading matches…</div>}
        {!loading && error && <div role="alert" className="rounded-2xl bg-red-500/10 border border-red-500/30 p-5 text-red-300">{error} <button className="underline ml-2" onClick={() => location.reload()}>Retry</button></div>}
        {!loading && !error && matches.length === 0 && <div className="rounded-2xl bg-[#151E27] border border-[#25313D] p-6 text-[#8995A3]">No matches are available yet.</div>}
        {!loading && !error && currentTab === 'home' && <HomeView matches={matches} onSelectMatch={id => { setActiveMatchId(id); setCurrentTab('match-centre'); }} setCurrentTab={setCurrentTab} />}
        {!loading && !error && activeMatch && currentTab === 'match-centre' && <MatchCentre match={activeMatch} onOpenPredictions={() => setCurrentTab('predictions')} />}
        {!loading && !error && activeMatch && currentTab === 'predictions' && <PredictionsView match={activeMatch} onOpenAuth={() => setIsAuthOpen(true)} />}
        {currentTab === 'leaderboard' && <LeaderboardView />}
        {!loading && !error && activeMatch && currentTab === 'chat' && <ChatView matchId={activeMatch.id} onOpenAuth={() => setIsAuthOpen(true)} />}
        {!loading && !error && activeMatch && currentTab === 'ai-analyst' && <AiAnalystView matchId={activeMatch.id} onOpenAuth={() => setIsAuthOpen(true)} />}
        {currentTab === 'profile' && user && <ProfileView user={user} onLogout={() => { void logout(); setCurrentTab('home'); }} />}
      </main>
      <MobileNav currentTab={currentTab} setCurrentTab={setCurrentTab} onSelectMatch={setActiveMatchId} />
      <AuthModal isOpen={isAuthOpen} onClose={() => setIsAuthOpen(false)} onLoginSuccess={() => setIsAuthOpen(false)} />
    </div>
  </LiveFeedProvider>;
}

export default function App() {
  return <AuthProvider><AppContent /></AuthProvider>;
}
