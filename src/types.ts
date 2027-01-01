export type MatchStatus = 'live' | 'upcoming' | 'completed';
export type BatterStatus = 'striker' | 'non_striker' | 'dismissed' | 'yet_to_bat';

export interface Batter {
  id: string;
  name: string;
  runs: number;
  balls: number;
  fours: number;
  sixes: number;
  strikeRate: number;
  isStriker: boolean;
  isNonStriker: boolean;
  status: BatterStatus;
  dismissalType?: string;
  dismissedBy?: string;
}

export interface Bowler {
  id: string;
  name: string;
  overs: string;
  maidens?: number;
  runs: number;
  wickets: number;
  economy: number;
}

export interface MatchScore {
  runs: number;
  wickets: number;
  overs: string;
}

export interface Innings {
  id: string;
  cycleId?: string;
  inningsNumber: number;
  teamName: string;
  score: MatchScore;
  target?: number;
  status: 'in_progress' | 'completed';
  oversLimit: number;
  batters: Batter[];
  bowlers: Bowler[];
  extras?: { wides: number; noBalls: number; byes: number; legByes: number };
  fallOfWickets: { batter: string; score: number; over: string }[];
}

export interface Match {
  id: string;
  slug: string;
  tournament: string;
  matchTitle: string;
  status: MatchStatus;
  teamA: {
    id: string;
    name: string;
    shortName: string;
    logoBg: string;
    score: string;
    innings?: Innings;
  };
  teamB: {
    id: string;
    name: string;
    shortName: string;
    logoBg: string;
    score: string;
    innings?: Innings;
  };
  currentSituation: string;
  venue: string;
  date: string;
  recentBalls: string[];
  currentOver: string;
  runRate: number;
  requiredRunRate?: number;
  target?: number;
  cycle?: {
    id: string;
    number: number;
    status: 'running' | 'completed';
    result: string | null;
    startedAt: string;
    completedAt: string | null;
    innings: Innings[];
  };
  currentScore?: string;
}

export interface CompletedMatchCycle {
  id: string;
  matchId: string;
  slug: string;
  cycleNumber: number;
  result: string | null;
  venue: string;
  startedAt: string;
  completedAt: string | null;
  homeTeam: { id: string; name: string; shortName: string; logoBg: string };
  awayTeam: { id: string; name: string; shortName: string; logoBg: string };
  innings: {
    id: string;
    inningsNumber: number;
    battingTeamId: string;
    runs: number;
    wickets: number;
    legalBalls: number;
    overs: string;
  }[];
}

export interface CompletedMatchCyclePage {
  cycles: CompletedMatchCycle[];
  total: number;
  limit: number;
  offset: number;
  hasMore: boolean;
}

export interface UserPrediction {
  id: string;
  matchId: string;
  inningsId: string;
  overNumber: number;
  bucket: '0-5' | '6-10' | '11+';
  settlementStatus: 'pending' | 'settled';
  actualRuns: number | null;
  awardedPoints: number | null;
  result: 'exact' | 'adjacent' | 'non_adjacent' | null;
}

export interface AIMessage {
  id: string;
  sender: 'user' | 'ai';
  text: string;
  timestamp: string;
}
