import React, { useEffect, useMemo, useState } from 'react';
import { MessageCircle, Radio, Send, ShieldCheck } from 'lucide-react';
import { api } from '../api/client';
import type { ApiChatMessage } from '../api/contracts';
import { useAuth } from '../auth/AuthContext';
import { useLiveFeed } from '../live/LiveFeedContext';

export const ChatView: React.FC<{ matchId: string; onOpenAuth: () => void }> = ({ matchId, onOpenAuth }) => {
  const { user } = useAuth();
  const { chatMessages, connectionStatus, connectionError } = useLiveFeed();
  const [messages, setMessages] = useState<ApiChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    setLoading(true); setError(null);
    api.chat(matchId, 0, 100).then(page => active && setMessages(current => {
      const bySeq = new Map(current.map(message => [message.chat_seq, message]));
      page.messages.forEach(message => bySeq.set(message.chat_seq, message));
      return [...bySeq.values()].sort((a, b) => a.chat_seq - b.chat_seq).slice(-200);
    })).catch(reason => active && setError(reason instanceof Error ? reason.message : 'Could not load chat.'))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [matchId]);
  const visibleMessages = useMemo(() => {
    const bySeq = new Map(messages.map(message => [message.chat_seq, message]));
    chatMessages.filter(message => message.match_id === matchId).forEach(message => bySeq.set(message.chat_seq, message));
    return [...bySeq.values()].sort((a, b) => a.chat_seq - b.chat_seq).slice(-200);
  }, [messages, chatMessages, matchId]);
  const send = async (event: React.FormEvent) => {
    event.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    if (!user) { onOpenAuth(); return; }
    setBusy(true); setError(null);
    try {
      const message = await api.sendChat(matchId, text);
      setMessages(current => [...current.filter(item => item.chat_seq !== message.chat_seq), message].sort((a, b) => a.chat_seq - b.chat_seq).slice(-200));
      setInput('');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Message could not be sent.'); }
    finally { setBusy(false); }
  };
  const feedState = !user ? 'Sign-in required for live chat' : connectionStatus === 'connected' ? 'Live' : connectionStatus === 'connecting' ? 'Connecting' : connectionStatus === 'reconnecting' ? 'Reconnecting' : 'Offline';

  return <div className="mx-auto max-w-5xl space-y-5 pb-10">
    <header className="kb-page-header"><div><p className="kb-kicker">The stands</p><h1 className="kb-title mt-2">Fan zone</h1><p className="mt-2 text-sm text-[#9aa59c]">Match talk, delivered live.</p></div><span className={`kb-pill ${connectionStatus === 'connected' ? 'kb-pill-live' : ''}`}><span className={`h-1.5 w-1.5 rounded-full ${connectionStatus === 'connected' ? 'bg-[#c8f36c]' : 'bg-[#879187]'}`} />{feedState} feed</span></header>
    <section className="kb-card flex min-h-[min(68vh,680px)] flex-col overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-[#29302a] bg-[#131815] px-4 py-3 sm:px-5"><div className="flex items-center gap-3"><MessageCircle className="h-4 w-4 text-[#c8f36c]" /><div><p className="text-xs font-extrabold text-white">Match conversation</p><p className="mt-0.5 text-[9px] text-[#859084]">Messages are moderated before delivery</p></div></div><span className="flex items-center gap-1.5 text-[9px] font-bold uppercase tracking-wider text-[#929c93]"><ShieldCheck className="h-3.5 w-3.5 text-[#a9c878]" />Moderated</span></div>
      <div className="flex-1 space-y-3 overflow-y-auto px-3 py-4 sm:px-5" role="log" aria-live="polite" aria-label="Match chat messages">
        {loading && <p className="animate-pulse py-5 text-center text-xs text-[#89948b]">Loading match conversation…</p>}
        {!loading && !visibleMessages.length && <div className="kb-empty mx-auto mt-5 max-w-md px-4 py-8 text-center"><MessageCircle className="mx-auto h-6 w-6 text-[#89948b]" /><p className="mt-3 text-sm font-bold text-white">No messages yet</p><p className="mt-1 text-xs">Be the first to talk about the match.</p></div>}
        {visibleMessages.map(message => { const isMe = message.user_id === user?.id; return <article key={message.message_id} className={`flex items-end gap-2.5 ${isMe ? 'flex-row-reverse' : ''}`}><span className={`grid h-8 w-8 shrink-0 place-items-center border text-[10px] font-black ${isMe ? 'border-[#c8f36c] bg-[#c8f36c] text-[#10160e]' : 'border-[#3a433a] bg-[#1c231d] text-[#cbd5c9]'}`}>{message.username.slice(0, 1).toUpperCase()}</span><div className={`max-w-[min(82%,560px)] ${isMe ? 'text-right' : ''}`}><div className={`mb-1 flex items-center gap-2 text-[9px] ${isMe ? 'justify-end' : ''}`}><span className="font-extrabold text-[#c9d2c7]">{message.username}</span><time className="text-[#7e897e]">{new Date(message.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</time></div><p className={`border px-3.5 py-2.5 text-left text-xs leading-5 ${isMe ? 'border-[#596a43] bg-[#26331f] text-[#eff5eb]' : 'border-[#303831] bg-[#171c19] text-[#dce2da]'}`}>{message.content}</p></div></article>; })}
      </div>
      {(error || connectionError) && <p role="alert" className="kb-alert mx-3 mb-3 px-3 py-2.5 text-xs sm:mx-5">{error ?? connectionError}</p>}
      <form onSubmit={send} className="border-t border-[#29302a] bg-[#101512] p-3 sm:p-4"><div className="flex items-center gap-2"><input aria-label="Chat message" value={input} onChange={event => setInput(event.target.value)} maxLength={500} placeholder={user ? 'Add to the match conversation…' : 'Sign in to join the conversation'} className="kb-field min-h-11 px-3.5 text-xs" /><button disabled={busy || !input.trim()} className="kb-button-primary min-h-11 shrink-0 px-4 text-xs">{busy ? 'Sending…' : 'Send'}<Send className="h-3.5 w-3.5" /></button></div><div className="mt-2 flex items-center justify-between gap-2 text-[9px] text-[#778278]"><span className="flex items-center gap-1"><Radio className="h-3 w-3" />5 messages per 10 seconds · moderated</span><span>{input.length}/500</span></div></form>
    </section>
  </div>;
};
