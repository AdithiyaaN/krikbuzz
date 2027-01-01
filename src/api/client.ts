import type {
  ApiChatMessage,
  AskMatchResponse,
  BallReplayResponse,
  ChatReplayResponse,
  CommentaryReplayResponse,
  CompletedMatchCyclePage,
  LeaderboardResponse,
  MatchDetail,
  MatchListItem,
  Prediction,
  PredictionBucket,
  PredictionMarket,
  PublicUser,
  TokenResponse,
  WebSocketTicket,
} from './contracts';

const TOKEN_KEY = 'krikbuzz.accessToken';
const AUTH_EXPIRED_EVENT = 'krikbuzz:auth-expired';
const REQUEST_TIMEOUT_MS = 12_000;

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly detail?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

function apiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim();
  return (configured || '/api').replace(/\/$/, '');
}

export function getApiBaseUrl(): string {
  return apiBaseUrl();
}

export function getAccessToken(): string | null {
  return typeof window === 'undefined' ? null : window.localStorage.getItem(TOKEN_KEY);
}

export function saveAccessToken(token: string): void {
  window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearAccessToken(notify = true): void {
  if (typeof window === 'undefined') return;
  window.localStorage.removeItem(TOKEN_KEY);
  if (notify) window.dispatchEvent(new CustomEvent(AUTH_EXPIRED_EVENT));
}

export function onAuthExpired(handler: () => void): () => void {
  if (typeof window === 'undefined') return () => undefined;
  window.addEventListener(AUTH_EXPIRED_EVENT, handler);
  return () => window.removeEventListener(AUTH_EXPIRED_EVENT, handler);
}

function errorMessage(detail: unknown, status: number): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map(item => typeof item === 'object' && item !== null && 'msg' in item ? String(item.msg) : String(item)).join(', ');
  }
  if (status === 401) return 'Your session expired. Please sign in again.';
  if (status === 422) return 'Please check the submitted information.';
  if (status === 429) return 'You are sending requests too quickly. Please try again shortly.';
  if (status === 503) return 'Chat moderation is temporarily unavailable. Please try again shortly.';
  return `Request failed (${status}). Please try again.`;
}

async function request<T>(path: string, init: RequestInit = {}, timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
  const token = getAccessToken();
  const headers = new Headers(init.headers);
  headers.set('Accept', 'application/json');
  if (init.body !== undefined) headers.set('Content-Type', 'application/json');
  if (token) headers.set('Authorization', `Bearer ${token}`);

  try {
    const response = await fetch(`${apiBaseUrl()}${path}`, { ...init, headers, signal: controller.signal });
    if (!response.ok) {
      let detail: unknown;
      try {
        detail = (await response.json())?.detail;
      } catch {
        detail = undefined;
      }
      if (response.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/register')) {
        clearAccessToken();
      }
      throw new ApiError(errorMessage(detail, response.status), response.status, detail);
    }
    if (response.status === 204) return undefined as T;
    return await response.json() as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('The request timed out. Please try again.', 408);
    }
    throw new ApiError('Could not reach the Krikbuzz API. Check your connection and try again.', 0);
  } finally {
    window.clearTimeout(timeout);
  }
}

function get<T>(path: string): Promise<T> {
  return request<T>(path, { method: 'GET' });
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
}

export const api = {
  register: (username: string, email: string, password: string) =>
    post<TokenResponse>('/auth/register', { username, email, password }),
  login: (email: string, password: string) => post<TokenResponse>('/auth/login', { email, password }),
  currentUser: () => get<PublicUser>('/auth/me'),
  logout: () => post<{ status: 'ok' }>('/auth/logout'),
  websocketTicket: () => post<WebSocketTicket>('/auth/ws-ticket'),
  matches: () => get<MatchListItem[]>('/matches'),
  completedMatchCycles: (limit = 20, offset = 0) =>
    get<CompletedMatchCyclePage>(`/matches/cycles/completed?limit=${limit}&offset=${offset}`),
  match: (matchId: string, cycleId?: string) =>
    get<MatchDetail>(`/matches/${encodeURIComponent(matchId)}${cycleId ? `?cycle_id=${encodeURIComponent(cycleId)}` : ''}`),
  balls: (matchId: string, since: number, limit = 100) =>
    get<BallReplayResponse>(`/matches/${encodeURIComponent(matchId)}/balls?since=${since}&limit=${limit}`),
  predictionMarkets: (matchId: string) => get<PredictionMarket[]>(`/matches/${encodeURIComponent(matchId)}/predictions/markets`),
  submitPrediction: (matchId: string, inningsId: string, overNumber: number, bucket: PredictionBucket) =>
    post<Prediction>(`/matches/${encodeURIComponent(matchId)}/predictions`, { innings_id: inningsId, over_number: overNumber, bucket }),
  myPredictions: (matchId: string) => get<Prediction[]>(`/matches/${encodeURIComponent(matchId)}/predictions/me`),
  leaderboard: (limit = 20, offset = 0) => get<LeaderboardResponse>(`/leaderboard?limit=${limit}&offset=${offset}`),
  chat: (matchId: string, since = 0, limit = 100) =>
    get<ChatReplayResponse>(`/matches/${encodeURIComponent(matchId)}/chat?since=${since}&limit=${limit}`),
  sendChat: (matchId: string, content: string) => post<ApiChatMessage>(`/matches/${encodeURIComponent(matchId)}/chat`, { content }),
  commentary: (matchId: string, since = 0, limit = 100) =>
    get<CommentaryReplayResponse>(`/matches/${encodeURIComponent(matchId)}/commentary?since=${since}&limit=${limit}`),
  askMatch: (matchId: string, question: string) => post<AskMatchResponse>(`/matches/${encodeURIComponent(matchId)}/ask`, { question }),
};

export function createWebSocketUrl(matchId: string, since: number, sinceChatSeq: number, sinceCommentarySeq: number): string {
  const base = apiBaseUrl();
  const resolvedBase = new URL(base, window.location.origin);
  const url = new URL('/ws', resolvedBase.origin);
  url.protocol = resolvedBase.protocol === 'https:' ? 'wss:' : 'ws:';
  url.searchParams.set('matchId', matchId);
  url.searchParams.set('since', String(since));
  url.searchParams.set('sinceChatSeq', String(sinceChatSeq));
  url.searchParams.set('sinceCommentarySeq', String(sinceCommentarySeq));
  return url.toString();
}
