import React from 'react';
import { Home, Activity, Radio, Trophy, Bot, MessageSquare } from 'lucide-react';

interface MobileNavProps {
  currentTab: string;
  setCurrentTab: (tab: string) => void;
  onSelectMatch: (matchId: string) => void;
}

export const MobileNav: React.FC<MobileNavProps> = ({ currentTab, setCurrentTab, onSelectMatch }) => {
  return (
    <div className="lg:hidden fixed bottom-0 left-0 right-0 z-40 bg-[#090D12]/95 backdrop-blur-md border-t border-[#25313D] px-2 py-1 pb-safe">
      <div className="grid grid-cols-6 items-center h-16">
        <button
          onClick={() => setCurrentTab('home')}
          className={`flex flex-col items-center justify-center py-1 transition-colors ${
            currentTab === 'home' ? 'text-[#B8F34A]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
          }`}
        >
          <Home className="w-5 h-5" />
          <span className="text-[10px] font-medium mt-1">Home</span>
        </button>

        <button
          onClick={() => setCurrentTab('match-centre')}
          className={`flex flex-col items-center justify-center py-1 transition-colors ${
            currentTab === 'match-centre' ? 'text-[#B8F34A]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
          }`}
        >
          <Activity className="w-5 h-5" />
          <span className="text-[10px] font-medium mt-1">Matches</span>
        </button>

        <button
          onClick={() => setCurrentTab('predictions')}
          className={`flex flex-col items-center justify-center py-1 transition-colors ${
            currentTab === 'predictions' ? 'text-[#B8F34A]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
          }`}
        >
          <Radio className="w-5 h-5" />
          <span className="text-[10px] font-medium mt-1">Predict</span>
        </button>

        <button
          onClick={() => setCurrentTab('leaderboard')}
          className={`flex flex-col items-center justify-center py-1 transition-colors ${
            currentTab === 'leaderboard' ? 'text-[#B8F34A]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
          }`}
        >
          <Trophy className="w-5 h-5" />
          <span className="text-[10px] font-medium mt-1">Ranks</span>
        </button>

        <button
          onClick={() => setCurrentTab('chat')}
          className={`flex flex-col items-center justify-center py-1 transition-colors ${
            currentTab === 'chat' ? 'text-[#B8F34A]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
          }`}
        >
          <MessageSquare className="w-5 h-5" />
          <span className="text-[10px] font-medium mt-1">Chat</span>
        </button>

        <button
          onClick={() => setCurrentTab('ai-analyst')}
          className={`flex flex-col items-center justify-center py-1 transition-colors ${
            currentTab === 'ai-analyst' ? 'text-[#B8F34A]' : 'text-[#8995A3] hover:text-[#F5F7FA]'
          }`}
        >
          <Bot className="w-5 h-5" />
          <span className="text-[10px] font-medium mt-1">Ask AI</span>
        </button>
      </div>
    </div>
  );
};
