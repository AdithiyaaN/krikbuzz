import React from 'react';
import { Activity, Home, MessageCircle, Radio, Trophy, WandSparkles } from 'lucide-react';

interface MobileNavProps {
  currentTab: string;
  setCurrentTab: (tab: string) => void;
}

const items = [
  { id: 'home', label: 'Scores', icon: Home },
  { id: 'match-centre', label: 'Live', icon: Activity },
  { id: 'predictions', label: 'Predict', icon: Radio },
  { id: 'leaderboard', label: 'Ranks', icon: Trophy },
  { id: 'chat', label: 'Chat', icon: MessageCircle },
  { id: 'ai-analyst', label: 'Ask', icon: WandSparkles },
];

export const MobileNav: React.FC<MobileNavProps> = ({ currentTab, setCurrentTab }) => <nav aria-label="Mobile navigation" className="fixed inset-x-0 bottom-0 z-40 border-t border-[#2a312b] bg-[#0b0f0d]/97 px-1 pb-[max(env(safe-area-inset-bottom),4px)] pt-1 backdrop-blur-xl xl:hidden">
  <div className="mx-auto grid h-[58px] max-w-xl grid-cols-6">
    {items.map(({ id, label, icon: Icon }) => <button key={id} aria-current={currentTab === id ? 'page' : undefined} onClick={() => setCurrentTab(id)} className={`flex min-w-0 flex-col items-center justify-center gap-1 text-[9px] font-bold transition-colors ${currentTab === id ? 'text-[#c8f36c]' : 'text-[#89948b]'}`}>
      <Icon className="h-[18px] w-[18px]" strokeWidth={currentTab === id ? 2.5 : 1.8} /><span className="truncate">{label}</span>
    </button>)}
  </div>
</nav>;
