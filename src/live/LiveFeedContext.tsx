import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { api, createWebSocketUrl } from '../api/client';
import type { ApiChatMessage, BallEvent, BallResponse, ChatEvent, CommentaryEvent, CommentaryRecord, MatchStateEvent } from '../api/contracts';

export interface FeedBall {
  type: 'ball';
  match_id: string;
  seq: number;
  cycle_id?: string;
  cycle_number?: number;
  innings_id?: string;
  innings_status?: 'in_progress' | 'completed';
  innings?: number;
  over: number;
  ball: number;
  striker: string;
  bowler: string;
  batter_runs: number;
  extras: Record<string, number>;
  total_runs: number;
  wicket: boolean;
  legal_delivery: boolean;
  total_score?: number;
  wickets?: number;
  overs?: string;
  run_rate?: number;
  timestamp: string;
}

export type FeedConnectionStatus = 'offline' | 'connecting' | 'connected' | 'reconnecting';

interface LiveFeedContextValue {
  matchId: string | null;
  balls: FeedBall[];
  chatMessages: ChatEvent[];
  commentary: CommentaryEvent[];
  matchState: MatchStateEvent | null;
  connectionStatus: FeedConnectionStatus;
  connectionError: string | null;
}

const LiveFeedContext = createContext<LiveFeedContextValue | null>(null);

const MAX_FEED_ITEMS = 200;

function cursorKey(matchId: string, kind: 'ball' | 'chat' | 'commentary') {
  return `krikbuzz.cursor.${matchId}.${kind}`;
}

function readCursor(key: string): number {
  const value = Number(window.sessionStorage.getItem(key) ?? 0);
  return Number.isSafeInteger(value) && value >= 0 ? value : 0;
}

function mapReplayBall(ball: BallResponse): FeedBall {
  return {
    type: 'ball', match_id: ball.match_id, seq: ball.seq, cycle_id: ball.cycle_id,
    cycle_number: ball.cycle_number, innings_id: ball.innings_id, over: ball.over_number, ball: ball.ball_number,
    striker: ball.striker_id, bowler: ball.bowler_id, batter_runs: ball.batter_runs, extras: ball.extras,
    total_runs: ball.total_runs, wicket: ball.wicket_type !== null, legal_delivery: ball.is_legal,
    timestamp: ball.occurred_at,
  };
}

function mergeBySequence<T>(current: T[], incoming: T[], sequence: (item: T) => number): T[] {
  const values = new Map(current.map(item => [sequence(item), item]));
  incoming.forEach(item => values.set(sequence(item), item));
  return [...values.values()].sort((left, right) => sequence(left) - sequence(right)).slice(-MAX_FEED_ITEMS);
}

function asChatEvent(message: ApiChatMessage): ChatEvent {
  return { ...message, type: 'chat.message' };
}

function asCommentaryEvent(message: CommentaryRecord): CommentaryEvent {
  return { ...message, type: 'ai.commentary' };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function isBallEvent(value: unknown): value is BallEvent {
  if (!isRecord(value)) return false;
  return value.type === 'ball'
    && typeof value.match_id === 'string'
    && typeof value.seq === 'number'
    && typeof value.over === 'number'
    && typeof value.ball === 'number'
    && typeof value.striker === 'string'
    && typeof value.bowler === 'string'
    && typeof value.batter_runs === 'number'
    && isRecord(value.extras)
    && typeof value.total_runs === 'number'
    && typeof value.wicket === 'boolean'
    && typeof value.legal_delivery === 'boolean'
    && typeof value.timestamp === 'string';
}

function isChatEvent(value: unknown): value is ChatEvent {
  if (!isRecord(value)) return false;
  return value.type === 'chat.message'
    && typeof value.message_id === 'string'
    && typeof value.match_id === 'string'
    && typeof value.chat_seq === 'number'
    && typeof value.user_id === 'string'
    && typeof value.username === 'string'
    && typeof value.content === 'string'
    && typeof value.timestamp === 'string';
}

function isCommentaryEvent(value: unknown): value is CommentaryEvent {
  if (!isRecord(value)) return false;
  return value.type === 'ai.commentary'
    && typeof value.commentary_id === 'string'
    && typeof value.match_id === 'string'
    && typeof value.commentary_seq === 'number'
    && typeof value.commentary_type === 'string'
    && typeof value.content === 'string'
    && typeof value.provider === 'string'
    && typeof value.model === 'string'
    && typeof value.timestamp === 'string';
}

function isMatchStateEvent(value: unknown): value is MatchStateEvent {
  return isRecord(value)
    && value.type === 'match.state'
    && typeof value.match_id === 'string'
    && typeof value.slug === 'string'
    && (value.status === 'live' || value.status === 'scheduled' || value.status === 'completed')
    && (value.cycle === null || isRecord(value.cycle))
    && (value.current_innings === null || isRecord(value.current_innings));
}

export const LiveFeedProvider: React.FC<React.PropsWithChildren<{ matchId: string | null; token: string | null }>> = ({ matchId, token, children }) => {
  const [balls, setBalls] = useState<FeedBall[]>([]);
  const [chatMessages, setChatMessages] = useState<ChatEvent[]>([]);
  const [commentary, setCommentary] = useState<CommentaryEvent[]>([]);
  const [matchState, setMatchState] = useState<MatchStateEvent | null>(null);
  const [connectionStatus, setConnectionStatus] = useState<FeedConnectionStatus>('offline');
  const [connectionError, setConnectionError] = useState<string | null>(null);

  useEffect(() => {
    setBalls([]);
    setChatMessages([]);
    setCommentary([]);
    setMatchState(null);
    setConnectionError(null);
    if (!matchId || !token) {
      setConnectionStatus('offline');
      return;
    }

    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let reconnectAttempt = 0;
    let eventChain = Promise.resolve();
    const ballKey = cursorKey(matchId, 'ball');
    const chatKey = cursorKey(matchId, 'chat');
    const commentaryKey = cursorKey(matchId, 'commentary');
    let ballCursor = readCursor(ballKey);
    let chatCursor = readCursor(chatKey);
    let commentaryCursor = readCursor(commentaryKey);

    const rememberBall = (event: FeedBall) => {
      if (event.seq <= ballCursor) return;
      ballCursor = event.seq;
      window.sessionStorage.setItem(ballKey, String(ballCursor));
      setBalls(current => mergeBySequence(current.filter(item => item.match_id === matchId), [event], item => item.seq));
    };

    const recoverBalls = async (throughSeq?: number) => {
      let hasMore = true;
      let guard = 0;
      while (hasMore && guard < 20 && !disposed) {
        guard += 1;
        const page = await api.balls(matchId, ballCursor, 100);
        page.balls.forEach(ball => rememberBall(mapReplayBall(ball)));
        hasMore = page.has_more;
        if (throughSeq !== undefined && ballCursor >= throughSeq) break;
      }
    };

    const rememberChat = (event: ChatEvent) => {
      if (event.chat_seq <= chatCursor) return;
      chatCursor = event.chat_seq;
      window.sessionStorage.setItem(chatKey, String(chatCursor));
      setChatMessages(current => mergeBySequence(current.filter(item => item.match_id === matchId), [event], item => item.chat_seq));
    };

    const recoverChat = async (throughSeq?: number) => {
      let hasMore = true;
      let guard = 0;
      while (hasMore && guard < 20 && !disposed) {
        guard += 1;
        const page = await api.chat(matchId, chatCursor, 100);
        page.messages.forEach(message => rememberChat(asChatEvent(message)));
        hasMore = page.has_more;
        if (throughSeq !== undefined && chatCursor >= throughSeq) break;
      }
    };

    const rememberCommentary = (event: CommentaryEvent) => {
      if (event.commentary_seq <= commentaryCursor) return;
      commentaryCursor = event.commentary_seq;
      window.sessionStorage.setItem(commentaryKey, String(commentaryCursor));
      setCommentary(current => mergeBySequence(current.filter(item => item.match_id === matchId), [event], item => item.commentary_seq));
    };

    const recoverCommentary = async (throughSeq?: number) => {
      let hasMore = true;
      let guard = 0;
      while (hasMore && guard < 20 && !disposed) {
        guard += 1;
        const page = await api.commentary(matchId, commentaryCursor, 100);
        page.commentary.forEach(message => rememberCommentary(asCommentaryEvent(message)));
        hasMore = page.has_more;
        if (throughSeq !== undefined && commentaryCursor >= throughSeq) break;
      }
    };

    const handleMessage = async (value: unknown) => {
      try {
        if (isBallEvent(value)) {
          if (value.seq > ballCursor + 1) await recoverBalls(value.seq);
          rememberBall(value);
        } else if (isChatEvent(value)) {
          if (value.chat_seq > chatCursor + 1) await recoverChat(value.chat_seq);
          rememberChat(value);
        } else if (isCommentaryEvent(value)) {
          if (value.commentary_seq > commentaryCursor + 1) await recoverCommentary(value.commentary_seq);
          rememberCommentary(value);
        } else if (isMatchStateEvent(value) && value.match_id === matchId) {
          setMatchState(current => {
            const oldKey = current ? `${current.cycle?.id ?? ''}:${current.cycle?.status ?? ''}:${current.current_innings?.id ?? ''}:${current.current_innings?.status ?? ''}:${current.status}` : '';
            const newKey = `${value.cycle?.id ?? ''}:${value.cycle?.status ?? ''}:${value.current_innings?.id ?? ''}:${value.current_innings?.status ?? ''}:${value.status}`;
            return oldKey === newKey ? current : value;
          });
        }
      } catch {
        setConnectionError('Live update recovery failed. Reconnecting to restore missed events.');
        socket?.close();
      }
    };

    const connect = async () => {
      if (disposed) return;
      setConnectionStatus(reconnectAttempt === 0 ? 'connecting' : 'reconnecting');
      try {
        const ticket = await api.websocketTicket();
        if (disposed) return;
        const url = createWebSocketUrl(matchId, ballCursor, chatCursor, commentaryCursor);
        socket = new WebSocket(url, ['krikbuzz-live-v1', `krikbuzz-ticket.${ticket.ticket}`]);
        socket.onopen = () => {
          reconnectAttempt = 0;
          setConnectionStatus('connected');
          setConnectionError(null);
        };
        socket.onmessage = message => {
          eventChain = eventChain.then(async () => {
            let payload: unknown;
            try { payload = JSON.parse(String(message.data)); } catch { return; }
            await handleMessage(payload);
          }).catch(() => undefined);
        };
        socket.onerror = () => socket?.close();
        socket.onclose = () => {
          if (disposed) return;
          setConnectionStatus('reconnecting');
          reconnectAttempt += 1;
          const delay = Math.min(1000 * (2 ** Math.min(reconnectAttempt - 1, 5)), 30_000);
          reconnectTimer = window.setTimeout(() => { void connect(); }, delay);
        };
      } catch (error) {
        if (disposed) return;
        setConnectionStatus('reconnecting');
        setConnectionError(error instanceof Error ? error.message : 'Unable to connect to the live feed.');
        reconnectAttempt += 1;
        const delay = Math.min(1000 * (2 ** Math.min(reconnectAttempt - 1, 5)), 30_000);
        reconnectTimer = window.setTimeout(() => { void connect(); }, delay);
      }
    };

    void connect();
    return () => {
      disposed = true;
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer);
      socket?.close(1000, 'Match changed or view closed');
    };
  }, [matchId, token]);

  const visibleBalls = useMemo(() => balls.filter(item => item.match_id === matchId), [balls, matchId]);
  const visibleChat = useMemo(() => chatMessages.filter(item => item.match_id === matchId), [chatMessages, matchId]);
  const visibleCommentary = useMemo(() => commentary.filter(item => item.match_id === matchId), [commentary, matchId]);
  const value = useMemo(() => ({ matchId, balls: visibleBalls, chatMessages: visibleChat, commentary: visibleCommentary, matchState, connectionStatus, connectionError }), [
    matchId, visibleBalls, visibleChat, visibleCommentary, matchState, connectionStatus, connectionError,
  ]);
  return <LiveFeedContext.Provider value={value}>{children}</LiveFeedContext.Provider>;
};

export function useLiveFeed(): LiveFeedContextValue {
  const context = useContext(LiveFeedContext);
  if (!context) throw new Error('useLiveFeed must be used within LiveFeedProvider');
  return context;
}
