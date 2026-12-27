import React from 'react';
import { Activity, Home, MessageCircle, Radio, Trophy, UserRound, WandSparkles } from 'lucide-react';
import { useLiveFeed } from '../live/LiveFeedContext';

interface NavbarProps {
  currentTab: string;
  setCurrentTab: (tab: string) => void;
  isLoggedIn: boolean;
  authLoading: boolean;
  onOpenAuth: () => void;
  username?: string;
}

const links = [
  { id: 'home', label: 'Scores', icon: Home },
  { id: 'match-centre', label: 'Match centre', icon: Activity },
  { id: 'predictions', label: 'Predictions', icon: Radio },
  { id: 'leaderboard', label: 'Leaderboard', icon: Trophy },
  { id: 'chat', label: 'Fan zone', icon: MessageCircle },
  { id: 'ai-analyst', label: 'Ask the Match', icon: WandSparkles },
];

export const Navbar: React.FC<NavbarProps> = ({ currentTab, setCurrentTab, isLoggedIn, authLoading, onOpenAuth, username }) => {
  const { connectionStatus } = useLiveFeed();
  const connectionLabel = authLoading
    ? 'RESTORING SESSION'
    : !isLoggedIn
    ? 'SIGN IN FOR LIVE'
    : connectionStatus === 'connected'
      ? 'LIVE DATA CONNECTED'
      : connectionStatus === 'connecting'
        ? 'CONNECTING TO LIVE'
        : connectionStatus === 'reconnecting'
          ? 'RECONNECTING'
          : 'LIVE DATA OFFLINE';
  const connectionActive = isLoggedIn && connectionStatus === 'connected';

  return <header className="sticky top-0 z-40 border-b border-[#252c28] bg-[#090c0d]/95 backdrop-blur-xl">
    <div className="kb-page flex h-[68px] items-center justify-between gap-4">
      <button onClick={() => setCurrentTab('home')} className="flex shrink-0 items-center gap-3 text-left" aria-label="Krikbuzz Live home">
        <span className="relative grid h-10 w-10 place-items-center border border-[#c8f36c]/45 bg-[#c8f36c] text-[15px] font-black tracking-[-.12em] text-[#0b100b]">
          KB<span className="absolute -right-1 -top-1 h-2 w-2 rounded-full bg-white" />
        </span>
        <span className="leading-none"><span className="block text-[17px] font-black tracking-[-.055em] text-white">KRIKBUZZ</span><span className="mt-1 block text-[9px] font-bold tracking-[.23em] text-[#a0aa9f]">LIVE CRICKET</span></span>
      </button>

      <nav aria-label="Main navigation" className="hidden items-center gap-1 xl:flex">
        {links.map(({ id, label, icon: Icon }) => <button key={id} aria-current={currentTab === id ? 'page' : undefined} onClick={() => setCurrentTab(id)} className={`flex items-center gap-2 border-b-2 px-3.5 py-[22px] text-[12px] font-bold transition-colors ${currentTab === id ? 'border-[#c8f36c] text-white' : 'border-transparent text-[#929c93] hover:text-white'}`}>
          <Icon className={`h-4 w-4 ${currentTab === id ? 'text-[#c8f36c]' : ''}`} strokeWidth={2} />{label}
        </button>)}
      </nav>

      <div className="flex shrink-0 items-center gap-3">
        <div className="hidden items-center gap-2 border-r border-[#303731] pr-4 text-[9px] font-extrabold tracking-[.1em] text-[#abb4ac] md:flex" aria-live="polite">
          <span className={`h-2 w-2 rounded-full ${connectionActive ? 'bg-[#c8f36c]' : 'bg-[#727b72]'}`} />{connectionLabel}
        </div>
        {isLoggedIn ? <button onClick={() => setCurrentTab('profile')} className="flex items-center gap-2 border border-[#343b35] bg-[#111615] px-2.5 py-2 text-xs font-bold text-white hover:border-[#768371]" aria-label={`Open ${username ?? 'user'} profile`}>
          <span className="grid h-6 w-6 place-items-center bg-[#c8f36c] text-[11px] font-black text-[#0c110c]">{(username || 'U').slice(0, 1).toUpperCase()}</span><span className="hidden max-w-24 truncate sm:block">{username}</span>
        </button> : authLoading ? <span role="status" className="px-2.5 py-2 text-[9px] font-bold text-[#9aa59c]">Restoring…</span> : <button onClick={onOpenAuth} className="kb-button-primary px-3.5 py-2 text-xs"><UserRound className="h-4 w-4" />Sign in</button>}
      </div>
    </div>
    <div className="h-[2px] bg-gradient-to-r from-[#c8f36c]/70 via-[#c8f36c]/15 to-transparent" />
  </header>;
};
