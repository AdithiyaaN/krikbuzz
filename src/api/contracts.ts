export type BackendMatchStatus = 'scheduled' | 'live' | 'completed';
export type PredictionBucket = '0-5' | '6-10' | '11+';

export interface PublicUser {
  id: string;
  username: string;
  email: string;
  role: 'user' | 'admin';
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: 'bearer';
  user: PublicUser;
}

export interface TeamResponse {
  id: string;
  name: string;
  short_name: string;
  logo_url: string | null;
}

export interface CurrentScoreResponse {
  innings_number: number;
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
}

export interface MatchListItem {
  id: string;
  slug: string;
  home_team: TeamResponse;
  away_team: TeamResponse;
  status: BackendMatchStatus;
  current_score: CurrentScoreResponse | null;
  current_innings: number | null;
  venue: string;
  scheduled_start: string;
}

export interface BatterStats {
  batter_id: string;
  runs: number;
  balls_faced: number;
  fours: number;
  sixes: number;
  strike_rate: number;
  status?: 'striker' | 'non_striker' | 'dismissed' | 'yet_to_bat';
  dismissal_type?: string | null;
  dismissed_by_bowler_id?: string | null;
}

export interface BowlerStats {
  bowler_id: string;
  legal_balls: number;
  overs: string;
  runs_conceded: number;
  wickets: number;
  economy: number;
}

export interface InningsDetail {
  id: string;
  cycle_id?: string;
  innings_number: number;
  batting_team: TeamResponse;
  bowling_team: TeamResponse;
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  overs_limit?: number;
  target: number | null;
  status: 'in_progress' | 'completed';
  striker_id: string | null;
  non_striker_id: string | null;
  current_bowler_id: string;
  dismissed_batter_ids?: string[];
  yet_to_bat_ids?: string[];
  batters: Record<string, BatterStats>;
  bowlers: Record<string, BowlerStats>;
  extras: { wides: number; no_balls: number; byes: number; leg_byes: number };
  run_rate: number;
}

export interface MatchCycleDetail {
  id: string;
  cycle_number: number;
  status: 'running' | 'completed';
  result: string | null;
  started_at: string;
  completed_at: string | null;
  innings: InningsDetail[];
}

export interface CompletedInningsSummary {
  id: string;
  innings_number: number;
  batting_team: TeamResponse;
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
}

export interface CompletedMatchCycle {
  id: string;
  match_id: string;
  slug: string;
  cycle_number: number;
  result: string | null;
  venue: string;
  started_at: string;
  completed_at: string | null;
  home_team: TeamResponse;
  away_team: TeamResponse;
  innings: CompletedInningsSummary[];
}

export interface CompletedMatchCyclePage {
  cycles: CompletedMatchCycle[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface MatchDetail extends Omit<MatchListItem, 'current_score' | 'current_innings'> {
  current_innings: InningsDetail | null;
  cycle?: MatchCycleDetail | null;
}

export interface BallResponse {
  id: string;
  match_id: string;
  innings_id: string;
  cycle_id?: string;
  cycle_number?: number;
  seq: number;
  over_number: number;
  ball_number: number;
  striker_id: string;
  non_striker_id: string;
  bowler_id: string;
  batter_runs: number;
  extras: Record<string, number>;
  total_runs: number;
  wicket_type: string | null;
  dismissed_batter_id: string | null;
  is_legal: boolean;
  occurred_at: string;
}

export interface BallReplayResponse {
  match_id: string;
  since: number;
  latest_seq: number;
  next_since: number | null;
  has_more: boolean;
  balls: BallResponse[];
}

export interface PredictionMarket {
  id: string;
  match_id: string;
  innings_id: string;
  cycle_number: number;
  innings_number: number;
  over_number: number;
  status: 'open' | 'locked' | 'settled';
  actual_runs: number | null;
  opened_at: string;
  locked_at: string | null;
  settled_at: string | null;
}

export interface Prediction {
  id: string;
  market_id: string;
  match_id: string;
  innings_id: string;
  over_number: number;
  bucket: PredictionBucket;
  settlement_status: 'pending' | 'settled';
  result: 'exact' | 'adjacent' | 'non_adjacent' | null;
  awarded_points: number | null;
  created_at: string;
  cycle_number?: number;
  innings_number?: number;
  market_status?: 'open' | 'locked' | 'settled';
  actual_runs?: number | null;
}

export interface LeaderboardEntry {
  rank: number;
  user_id: string;
  username: string;
  total_points: number;
  predictions: number;
  settled_predictions: number;
  exact_predictions: number;
  adjacent_predictions: number;
  success_rate: number;
}

export interface LeaderboardResponse {
  items: LeaderboardEntry[];
  limit: number;
  offset: number;
}

export interface ApiChatMessage {
  message_id: string;
  match_id: string;
  chat_seq: number;
  user_id: string;
  username: string;
  content: string;
  timestamp: string;
}

export interface ChatReplayResponse {
  match_id: string;
  since: number;
  latest_chat_seq: number;
  next_since: number | null;
  has_more: boolean;
  messages: ApiChatMessage[];
}

export interface CommentaryRecord {
  commentary_id: string;
  match_id: string;
  ball_id: string | null;
  commentary_seq: number;
  commentary_type: string;
  content: string;
  provider: string;
  model: string;
  timestamp: string;
}

export interface CommentaryReplayResponse {
  match_id: string;
  since: number;
  latest_commentary_seq: number;
  next_since: number | null;
  has_more: boolean;
  commentary: CommentaryRecord[];
}

export interface AskMatchResponse {
  answer: string;
  match_id: string;
  facts: { key: string; value: string; source: string; reference: string | null }[];
  provider: string;
  model: string;
}

export interface BallEvent {
  type: 'ball';
  match_id: string;
  seq: number;
  cycle_id?: string;
  cycle_number?: number;
  innings_id?: string;
  innings: number;
  innings_status?: 'in_progress' | 'completed';
  over: number;
  ball: number;
  striker: string;
  bowler: string;
  batter_runs: number;
  extras: Record<string, number>;
  total_runs: number;
  wicket: boolean;
  legal_delivery: boolean;
  total_score: number;
  wickets: number;
  overs: string;
  run_rate: number;
  timestamp: string;
}

export interface MatchStateEvent {
  type: 'match.state';
  match_id: string;
  slug: string;
  status: BackendMatchStatus;
  venue?: string;
  cycle: {
    id: string;
    cycle_number: number;
    status: 'running' | 'completed';
    result: string | null;
    started_at: string;
    completed_at: string | null;
  } | null;
  current_innings: {
    id: string;
    cycle_id: string;
    innings_number: number;
    status: 'in_progress' | 'completed';
    batting_team: { id: string; name: string; short_name: string } | null;
    bowling_team: { id: string; name: string; short_name: string } | null;
    runs: number;
    wickets: number;
    legal_balls: number;
    overs_limit: number;
    target: number | null;
  } | null;
}

export interface ChatEvent extends ApiChatMessage {
  type: 'chat.message';
}

export interface CommentaryEvent extends CommentaryRecord {
  type: 'ai.commentary';
}

export interface WebSocketTicket {
  ticket: string;
  expires_in: number;
  token_type: 'websocket_ticket';
}
