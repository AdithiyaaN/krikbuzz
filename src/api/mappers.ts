import type { BallResponse, MatchDetail, MatchListItem } from './contracts';
import type { FeedBall } from '../live/LiveFeedContext';
import type { Batter, Bowler, Innings, Match } from '../types';

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

function scoreText(runs: number, wickets: number, overs: string): string {
  return `${runs}/${wickets} (${overs} ov)`;
}

function mapInnings(detail: MatchDetail['current_innings']): Innings | undefined {
  if (!detail) return undefined;
  const batters: Batter[] = Object.values(detail.batters).map((batter, index) => ({
    id: batter.batter_id,
    name: `Batter ${index + 1}`,
    runs: batter.runs,
    balls: batter.balls_faced,
    fours: batter.fours,
    sixes: batter.sixes,
    strikeRate: Number(batter.strike_rate.toFixed(2)),
    isStriker: batter.batter_id === detail.striker_id,
  }));
  const bowlers: Bowler[] = Object.values(detail.bowlers).map((bowler, index) => ({
    id: bowler.bowler_id,
    name: `Bowler ${index + 1}`,
    overs: bowler.overs,
    runs: bowler.runs_conceded,
    wickets: bowler.wickets,
    economy: Number(bowler.economy.toFixed(2)),
  }));
  bowlers.sort((left, right) => Number(right.id === detail.current_bowler_id) - Number(left.id === detail.current_bowler_id));
  return {
    id: detail.id,
    inningsNumber: detail.innings_number,
    teamName: detail.batting_team.name,
    score: { runs: detail.runs, wickets: detail.wickets, overs: detail.overs },
    target: detail.target ?? undefined,
    batters,
    bowlers,
    extras: { wides: detail.extras.wides, noBalls: detail.extras.no_balls, byes: detail.extras.byes, legByes: detail.extras.leg_byes },
    fallOfWickets: [],
  };
}

function baseMatch(summary: MatchListItem): Match {
  const status = summary.status === 'scheduled' ? 'upcoming' : summary.status;
  const currentScore = summary.current_score;
  const score = currentScore ? scoreText(currentScore.runs, currentScore.wickets, currentScore.overs) : 'Score unavailable';
  return {
    id: summary.id,
    slug: summary.slug,
    tournament: '',
    matchTitle: summary.slug,
    status,
    teamA: {
      id: summary.home_team.id, name: summary.home_team.name, shortName: summary.home_team.short_name,
      logoBg: 'bg-[#42523c]', score: '—',
    },
    teamB: {
      id: summary.away_team.id, name: summary.away_team.name, shortName: summary.away_team.short_name,
      logoBg: 'bg-[#303e39]', score: '—',
    },
    currentSituation: currentScore
      ? `Innings ${currentScore.innings_number}: ${score}.`
      : status === 'completed' ? 'Match completed.' : 'Match has not started.',
    venue: summary.venue,
    date: formatDate(summary.scheduled_start),
    recentBalls: [],
    currentOver: currentScore?.overs ?? '—',
    runRate: 0,
    currentScore: currentScore ? score : undefined,
  };
}

export function mapMatchSummary(summary: MatchListItem): Match {
  return baseMatch(summary);
}

export function mapMatchDetail(detail: MatchDetail, summary?: MatchListItem): Match {
  const match = baseMatch(summary ?? {
    ...detail,
    current_score: detail.current_innings ? {
      innings_number: detail.current_innings.innings_number,
      runs: detail.current_innings.runs,
      wickets: detail.current_innings.wickets,
      legal_balls: detail.current_innings.legal_balls,
      overs: detail.current_innings.overs,
    } : null,
    current_innings: detail.current_innings?.innings_number ?? null,
  });
  const current = detail.current_innings;
  if (!current) return match;
  const innings = mapInnings(current);
  const isHomeBatting = current.batting_team.id === detail.home_team.id;
  if (isHomeBatting) {
    match.teamA.innings = innings;
    match.teamA.score = scoreText(current.runs, current.wickets, current.overs);
  } else {
    match.teamB.innings = innings;
    match.teamB.score = scoreText(current.runs, current.wickets, current.overs);
  }
  match.currentOver = current.overs;
  match.runRate = Number(current.run_rate.toFixed(2));
  match.target = current.target ?? undefined;
  match.currentSituation = current.target
    ? `${current.batting_team.name} batting · target ${current.target}.`
    : `${current.batting_team.name} batting in innings ${current.innings_number}.`;
  match.currentScore = scoreText(current.runs, current.wickets, current.overs);
  return match;
}

export function mapBallResult(ball: BallResponse | FeedBall): string {
  if (('wicket' in ball && ball.wicket) || ('wicket_type' in ball && ball.wicket_type)) return 'W';
  if ('extras' in ball && Number(ball.extras.wide ?? 0) > 0) return 'WD';
  if ('extras' in ball && Number(ball.extras.no_ball ?? 0) > 0) return 'NB';
  return String(ball.total_runs);
}

export function mapBallReplayItem(ball: BallResponse | FeedBall): {
  id: string;
  overNumber: string;
  result: string;
  runs: number;
  isWicket: boolean;
  commentary: string;
  timestamp: string;
} {
  const over = 'over_number' in ball ? ball.over_number : ball.over;
  const number = 'ball_number' in ball ? ball.ball_number : ball.ball;
  const wicket = 'wicket_type' in ball ? ball.wicket_type !== null : ball.wicket;
  return {
    id: 'id' in ball ? ball.id : `${ball.match_id}-${ball.seq}`,
    overNumber: `${over}.${number}`,
    result: mapBallResult(ball),
    runs: ball.total_runs,
    isWicket: wicket,
    commentary: `Delivery ${over}.${number}: ${ball.total_runs} total runs${wicket ? ' · wicket' : ''}.`,
    timestamp: 'timestamp' in ball ? ball.timestamp : ball.occurred_at,
  };
}
