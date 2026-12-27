import React, { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, Bot, Check, CircleHelp, MessageSquareText, Send, Sparkles, UserRound } from 'lucide-react';
import { api } from '../api/client';
import type { AskMatchResponse, CommentaryRecord } from '../api/contracts';
import { useLiveFeed } from '../live/LiveFeedContext';
import { useAuth } from '../auth/AuthContext';

interface AnalystMessage {
  id: string;
  sender: 'user' | 'ai';
  text: string;
  timestamp: string;
  source?: string;
  factsCount?: number;
}

export const AiAnalystView: React.FC<{ matchId: string; onOpenAuth: () => void }> = ({ matchId, onOpenAuth }) => {
  const { user } = useAuth();
  const { commentary: liveCommentary } = useLiveFeed();
  const [messages, setMessages] = useState<AnalystMessage[]>([]);
  const [commentary, setCommentary] = useState<CommentaryRecord[]>([]);
  const [input, setInput] = useState('');
  const [pending, setPending] = useState(false);
  const [commentaryLoading, setCommentaryLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [commentaryError, setCommentaryError] = useState<string | null>(null);
  const suggested = ['What is the current score?', 'How many wickets have fallen?', 'What is the required run rate?', 'How many runs did the last over produce?'];

  useEffect(() => {
    let active = true;
    setCommentaryLoading(true); setCommentaryError(null);
    api.commentary(matchId, 0, 100).then(page => active && setCommentary(current => {
      const bySeq = new Map(current.map(item => [item.commentary_seq, item]));
      page.commentary.forEach(item => bySeq.set(item.commentary_seq, item));
      return [...bySeq.values()].sort((a, b) => a.commentary_seq - b.commentary_seq).slice(-200);
    })).catch(reason => active && setCommentaryError(reason instanceof Error ? reason.message : 'Could not load commentary.'))
      .finally(() => active && setCommentaryLoading(false));
    return () => { active = false; };
  }, [matchId]);
  const visibleCommentary = useMemo(() => {
    const bySeq = new Map(commentary.filter(item => item.match_id === matchId).map(item => [item.commentary_seq, item]));
    liveCommentary.filter(item => item.match_id === matchId).forEach(item => bySeq.set(item.commentary_seq, item));
    return [...bySeq.values()].sort((a, b) => a.commentary_seq - b.commentary_seq).slice(-100);
  }, [commentary, liveCommentary, matchId]);
  const ask = async (question = input) => {
    const trimmed = question.trim();
    if (!trimmed || pending) return;
    if (!user) { onOpenAuth(); return; }
    setMessages(current => [...current, { id: `q-${Date.now()}`, sender: 'user', text: trimmed, timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }]);
    setInput(''); setPending(true); setError(null);
    try {
      const result: AskMatchResponse = await api.askMatch(matchId, trimmed);
      const source = result.provider === 'deterministic' ? 'Persisted-data fallback' : `${result.provider}${result.model ? ` · ${result.model}` : ''}`;
      setMessages(current => [...current, { id: `a-${Date.now()}`, sender: 'ai', text: result.answer, timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), source, factsCount: result.facts.length }]);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Ask the Match could not respond.'); }
    finally { setPending(false); }
  };

  return <div className="mx-auto max-w-5xl space-y-5 pb-10">
    <header className="kb-page-header"><div><p className="kb-kicker">Match analyst</p><h1 className="kb-title mt-2">Ask the Match</h1><p className="mt-2 text-sm text-[#9aa59c]">Questions answered from persisted match facts.</p></div><span className="kb-pill border-[#384631] bg-[#151b13] text-[#c8f36c]"><Sparkles className="h-3.5 w-3.5" />Grounded analysis</span></header>
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(260px,.65fr)]">
      <section className="kb-card flex min-h-[min(66vh,660px)] min-w-0 flex-col overflow-hidden">
        <div className="flex items-center gap-3 border-b border-[#29302a] bg-[#131815] px-4 py-3.5 sm:px-5"><span className="grid h-9 w-9 place-items-center border border-[#48583b] bg-[#1d2819] text-[#c8f36c]"><Bot className="h-5 w-5" /></span><div className="min-w-0"><h2 className="text-xs font-extrabold text-white">Krikbuzz match analyst</h2><p className="mt-0.5 text-[9px] text-[#89948b]">Match data first · opinions labelled by context</p></div><span className="ml-auto hidden items-center gap-1.5 text-[9px] font-bold uppercase tracking-wider text-[#93a080] sm:flex"><span className="h-1.5 w-1.5 rounded-full bg-[#c8f36c]" />Data grounded</span></div>
        <div className="flex-1 space-y-4 overflow-y-auto px-3 py-4 sm:px-5" aria-live="polite">
          {!messages.length && <div className="kb-empty mx-auto mt-2 max-w-md px-4 py-8 text-center"><CircleHelp className="mx-auto h-6 w-6 text-[#a9b397]" /><p className="mt-3 text-sm font-extrabold text-white">Bring the score into focus</p><p className="mt-1 text-xs leading-5">Ask about innings, overs, wickets, batters or the chase. Missing facts are identified rather than filled in.</p></div>}
          {messages.map(message => <article key={message.id} className={`flex items-start gap-2.5 ${message.sender === 'user' ? 'flex-row-reverse' : ''}`}>
            <span className={`grid h-8 w-8 shrink-0 place-items-center border ${message.sender === 'ai' ? 'border-[#526144] bg-[#20291b] text-[#c8f36c]' : 'border-[#3b443b] bg-[#1d231e] text-[#d9e1d7]'}`}>{message.sender === 'ai' ? <Bot className="h-4 w-4" /> : <UserRound className="h-4 w-4" />}</span>
            <div className={`min-w-0 max-w-[min(88%,640px)] ${message.sender === 'user' ? 'text-right' : ''}`}><div className={`mb-1 flex items-center gap-2 text-[9px] ${message.sender === 'user' ? 'justify-end' : ''}`}><span className="font-extrabold text-[#dce3da]">{message.sender === 'ai' ? 'Krikbuzz analyst' : 'You'}</span><time className="text-[#7e897e]">{message.timestamp}</time></div>
              <div className={`break-words border px-3.5 py-3 text-left text-xs leading-6 ${message.sender === 'ai' ? 'border-[#303a30] bg-[#171c18] text-[#e5ebe3]' : 'border-[#596943] bg-[#24301c] text-[#f1f6ec]'}`}>{message.text}</div>
              {message.source && <div className={`mt-1.5 flex flex-wrap items-center gap-1.5 text-[9px] font-semibold text-[#89948b] ${message.sender === 'user' ? 'justify-end' : ''}`}><Check className="h-3 w-3 text-[#b8d785]" /><span>{message.source}</span>{message.factsCount !== undefined && <span>· {message.factsCount} persisted facts</span>}</div>}
            </div>
          </article>)}
          {pending && <div className="flex items-center gap-2 pl-10 text-[10px] text-[#9ca89a]" role="status"><span className="h-2 w-2 animate-pulse rounded-full bg-[#c8f36c]" />Checking match facts and preparing answer…</div>}
        </div>
        {error && <p role="alert" className="kb-alert mx-3 mb-3 px-3 py-2.5 text-xs sm:mx-5">{error}</p>}
        <form onSubmit={event => { event.preventDefault(); void ask(); }} className="border-t border-[#29302a] bg-[#101512] p-3 sm:p-4"><div className="flex items-center gap-2"><input value={input} onChange={event => setInput(event.target.value)} maxLength={500} aria-label="Ask a question about the match" placeholder={user ? 'Ask about this match…' : 'Sign in to ask the analyst'} className="kb-field min-h-11 px-3.5 text-xs" /><button disabled={pending || !input.trim()} className="kb-button-primary min-h-11 shrink-0 px-4 text-xs">{pending ? 'Thinking…' : 'Ask'}<Send className="h-3.5 w-3.5" /></button></div><div className="mt-2 flex items-center justify-between gap-2 text-[9px] text-[#778278]"><span>Answers can fall back to deterministic match facts if AI is unavailable.</span><span>{input.length}/500</span></div></form>
      </section>

      <aside className="space-y-4">
        <section className="kb-card p-4 sm:p-5"><p className="kb-kicker">Suggested questions</p><div className="mt-3 space-y-1.5">{suggested.map(question => <button key={question} disabled={pending} onClick={() => void ask(question)} className="group flex w-full items-center justify-between gap-3 border border-transparent bg-[#0d110f] px-3 py-3 text-left text-[11px] font-semibold text-[#c3ccc1] transition-colors hover:border-[#3c4639] hover:text-white disabled:opacity-50"><span>{question}</span><ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-[#829279] group-hover:text-[#c8f36c]" /></button>)}</div></section>
        <section className="kb-card p-4 sm:p-5"><div className="flex items-center justify-between gap-2"><div><p className="kb-kicker">From the commentary box</p><h2 className="mt-1 text-sm font-extrabold text-white">Recent AI commentary</h2></div><span className="grid h-8 w-8 place-items-center border border-[#343e34] bg-[#182018]"><MessageSquareText className="h-4 w-4 text-[#a9c878]" /></span></div>{commentaryError && <p role="alert" className="mt-3 text-[10px] text-[#ffaaa1]">{commentaryError}</p>}{commentaryLoading && <p className="mt-3 animate-pulse text-[10px] text-[#879284]">Loading commentary…</p>}{!commentaryLoading && !commentaryError && !visibleCommentary.length && <p className="mt-3 text-[10px] text-[#879284]">No commentary has been persisted yet.</p>}<div className="mt-3 space-y-2">{visibleCommentary.slice(-4).reverse().map(item => <article key={item.commentary_id} className="border-l border-[#61764b] bg-[#0d110f] px-3 py-2"><p className="text-[11px] leading-5 text-[#c6cec4]">{item.content}</p></article>)}</div></section>
        <div className="flex items-start gap-2 px-1 text-[10px] leading-5 text-[#788479]"><Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8ba66a]" />Provider and model are shown with each answer when the API supplies them.</div>
      </aside>
    </div>
  </div>;
};
