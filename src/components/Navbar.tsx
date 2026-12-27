import React from 'react';
import { Radio, Trophy, MessageSquare, Bot, User, Home, Activity } from 'lucide-react';

interface NavbarProps {
  currentTab: string;
  setCurrentTab: (tab: string) => void;
  activeLiveMatchId: string;
  onSelectMatch: (matchId: string) => void;
  isLoggedIn: boolean;
  onOpenAuth: () => void;
  userAvatar?: string;
  username?: string;
}

export const Navbar: React.FC<NavbarProps> = ({
  currentTab,
  setCurrentTab,
  onSelectMatch,
  isLoggedIn,
  onOpenAuth,
  userAvatar,
  username
}) => {
  return (
    <header className="sticky top-0 z-50 bg-[#090D12]/90 backdrop-blur-md border-b border-[#25313D] px-4 lg:px-8 py-3">
      <div className="max-w-7xl mx-auto flex items-center justify-between gap-4">
        {/* Zone 1: Logo & LIVE indicator */}
        <div className="flex items-center gap-4">
          <button 
            onClick={() => setCurrentTab('home')}
            className="flex items-center gap-2.5 text-left group focus:outline-none"
          >
            <div className="w-9 h-9 rounded-xl bg-[#B8F34A] flex items-center justify-center font-black text-[#090D12] text-lg tracking-tighter shadow-lg shadow-[#B8F34A]/20 group-hover:scale-105 transition-transform">
              KB
            </div>
            <div>
              <div className="font-extrabold text-lg text-[#F5F7FA] tracking-tight flex items-center gap-2">
                Krikbuzz <span className="text-[#B8F34A]">Live</span>
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-red-500/10 border border-red-500/30 text-red-400 text-[10px] font-bold uppercase tracking-wider animate-pulse">
                  <span className="w-1.5 h-1.5 rounded-full bg-red-500 animate-ping"></span>
                  LIVE
                </span>
              </div>
            </div>
          </button>
        </div>

        {/* Zone 2: Navigation Links (Desktop) */}
        <nav className="hidden lg:flex items-center gap-1 bg-[#151E27] border border-[#25313D] p-1 rounded-xl">
          <button
            onClick={() => setCurrentTab('home')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              currentTab === 'home' 
                ? 'bg-[#B8F34A] text-[#090D12] font-semibold' 
                : 'text-[#8995A3] hover:text-[#F5F7FA] hover:bg-[#111820]'
            }`}
          >
            <Home className="w-4 h-4" />
            Home
          </button>
          
          <button
              onClick={() => setCurrentTab('match-centre')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              currentTab === 'match-centre' 
                ? 'bg-[#B8F34A] text-[#090D12] font-semibold' 
                : 'text-[#8995A3] hover:text-[#F5F7FA] hover:bg-[#111820]'
            }`}
          >
            <Activity className="w-4 h-4" />
            Match Centre
          </button>

          <button
            onClick={() => setCurrentTab('predictions')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              currentTab === 'predictions' 
                ? 'bg-[#B8F34A] text-[#090D12] font-semibold' 
                : 'text-[#8995A3] hover:text-[#F5F7FA] hover:bg-[#111820]'
            }`}
          >
            <Radio className="w-4 h-4" />
            Predictions
          </button>

          <button
            onClick={() => setCurrentTab('leaderboard')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              currentTab === 'leaderboard' 
                ? 'bg-[#B8F34A] text-[#090D12] font-semibold' 
                : 'text-[#8995A3] hover:text-[#F5F7FA] hover:bg-[#111820]'
            }`}
          >
            <Trophy className="w-4 h-4" />
            Leaderboard
          </button>

          <button
            onClick={() => setCurrentTab('chat')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              currentTab === 'chat' 
                ? 'bg-[#B8F34A] text-[#090D12] font-semibold' 
                : 'text-[#8995A3] hover:text-[#F5F7FA] hover:bg-[#111820]'
            }`}
          >
            <MessageSquare className="w-4 h-4" />
            Fan Chat
          </button>

          <button
            onClick={() => setCurrentTab('ai-analyst')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              currentTab === 'ai-analyst' 
                ? 'bg-[#B8F34A] text-[#090D12] font-semibold' 
                : 'text-[#8995A3] hover:text-[#F5F7FA] hover:bg-[#111820]'
            }`}
          >
            <Bot className="w-4 h-4 text-[#B8F34A]" />
            Ask AI
          </button>
        </nav>

        {/* Zone 3: Profile / Login Action */}
        <div className="flex items-center gap-3">
          {isLoggedIn ? (
            <button
              onClick={() => setCurrentTab('profile')}
              className="flex items-center gap-2.5 bg-[#151E27] hover:bg-[#25313D] border border-[#25313D] px-3.5 py-2 rounded-xl transition-colors"
            >
              <span aria-label={username || 'Profile'} className="w-7 h-7 rounded-full bg-[#111820] border border-[#B8F34A] text-[#B8F34A] text-xs font-bold flex items-center justify-center">
                {(username || 'P').slice(0, 1).toUpperCase()}
              </span>
              <span className="hidden sm:inline text-sm font-semibold text-[#F5F7FA]">
                {username || 'Alex'}
              </span>
            </button>
          ) : (
            <button
              onClick={onOpenAuth}
              className="flex items-center gap-2 bg-[#B8F34A] hover:bg-[#a3db3a] text-[#090D12] font-bold px-4 py-2 rounded-xl text-sm transition-all shadow-lg shadow-[#B8F34A]/15 active:scale-95"
            >
              <User className="w-4 h-4" />
              Sign In
            </button>
          )}
        </div>
      </div>

      {/* Mobile bottom navigation bar handled in main layout */}
    </header>
  );
};
