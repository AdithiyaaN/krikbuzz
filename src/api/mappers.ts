import type { BallResponse, CompletedMatchCycle as CompletedMatchCycleContract, CompletedMatchCyclePage as CompletedMatchCyclePageContract, InningsDetail, MatchDetail, MatchListItem } from './contracts';
import type { FeedBall } from '../live/LiveFeedContext';
import type { Batter, Bowler, CompletedMatchCycle, CompletedMatchCyclePage, Innings, Match } from '../types';

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

function scoreText(runs: number, wickets: number, overs: string): string {
  return `${runs}/${wickets} (${overs} ov)`;
}

function playerLabel(id: string, role: 'Batter' | 'Bowler'): string {
  const number = id.match(/(?:BAT|BOWL)-(\d+)$/)?.[1];
  return number ? `${role} ${Number(number)}` : role;
}

function mapInnings(detail: InningsDetail): Innings {
  const batters: Batter[] = Object.values(detail.batters)
    .sort((left, right) => left.batter_id.localeCompare(right.batter_id))
    .map(batter => {
      const status = batter.status
        ?? (batter.batter_id === detail.striker_id ? 'striker'
          : batter.batter_id === detail.non_striker_id ? 'non_striker'
            : detail.dismissed_batter_ids?.includes(batter.batter_id) ? 'dismissed' : 'yet_to_bat');
      return {
        id: batter.batter_id,
        name: playerLabel(batter.batter_id, 'Batter'),
        runs: batter.runs,
        balls: batter.balls_faced,
        fours: batter.fours,
        sixes: batter.sixes,
        strikeRate: Number(batter.strike_rate.toFixed(2)),
        isStriker: status === 'striker',
        isNonStriker: status === 'non_striker',
        status,
        dismissalType: batter.dismissal_type ?? undefined,
        dismissedBy: batter.dismissed_by_bowler_id ? playerLabel(batter.dismissed_by_bowler_id, 'Bowler') : undefined,
      };
    });
  const bowlers: Bowler[] = Object.values(detail.bowlers).sort((left, right) => left.bowler_id.localeCompare(right.bowler_id)).map(bowler => ({
    id: bowler.bowler_id,
    name: playerLabel(bowler.bowler_id, 'Bowler'),
    overs: bowler.overs,
    runs: bowler.runs_conceded,
    wickets: bowler.wickets,
    economy: Number(bowler.economy.toFixed(2)),
  }));
  bowlers.sort((left, right) => Number(right.id === detail.current_bowler_id) - Number(left.id === detail.current_bowler_id));
  return {
    id: detail.id,
    cycleId: detail.cycle_id,
    inningsNumber: detail.innings_number,
    teamName: detail.batting_team.name,
    score: { runs: detail.runs, wickets: detail.wickets, overs: detail.overs },
    target: detail.target ?? undefined,
    status: detail.status,
    oversLimit: detail.overs_limit ?? 20,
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

function mapCompletedCycle(item: CompletedMatchCycleContract): CompletedMatchCycle {
  const mapTeam = (team: CompletedMatchCycleContract['home_team'], logoBg: string) => ({
    id: team.id,
    name: team.name,
    shortName: team.short_name,
    logoBg,
  });
  return {
    id: item.id,
    matchId: item.match_id,
    slug: item.slug,
    cycleNumber: item.cycle_number,
    result: item.result,
    venue: item.venue,
    startedAt: item.started_at,
    completedAt: item.completed_at,
    homeTeam: mapTeam(item.home_team, 'bg-[#42523c]'),
    awayTeam: mapTeam(item.away_team, 'bg-[#303e39]'),
    innings: item.innings.map(innings => ({
      id: innings.id,
      inningsNumber: innings.innings_number,
      battingTeamId: innings.batting_team.id,
      runs: innings.runs,
      wickets: innings.wickets,
      legalBalls: innings.legal_balls,
      overs: innings.overs,
    })),
  };
}

export function mapCompletedMatchCycles(page: CompletedMatchCyclePageContract): CompletedMatchCyclePage {
  return {
    cycles: page.cycles.map(mapCompletedCycle),
    total: page.total,
    limit: page.limit,
    offset: page.offset,
    hasMore: page.has_more,
  };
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
  const cycleInnings = detail.cycle?.innings.map(mapInnings) ?? [innings];
  for (const cycleInningsDetail of cycleInnings) {
    const isHomeBatting = cycleInningsDetail.teamName === detail.home_team.name;
    if (isHomeBatting) {
      match.teamA.innings = cycleInningsDetail;
      match.teamA.score = scoreText(cycleInningsDetail.score.runs, cycleInningsDetail.score.wickets, cycleInningsDetail.score.overs);
    } else {
      match.teamB.innings = cycleInningsDetail;
      match.teamB.score = scoreText(cycleInningsDetail.score.runs, cycleInningsDetail.score.wickets, cycleInningsDetail.score.overs);
    }
  }
  match.cycle = detail.cycle ? {
    id: detail.cycle.id,
    number: detail.cycle.cycle_number,
    status: detail.cycle.status,
    result: detail.cycle.result,
    startedAt: detail.cycle.started_at,
    completedAt: detail.cycle.completed_at,
    innings: cycleInnings,
  } : undefined;
  match.currentOver = current.overs;
  match.runRate = Number(current.run_rate.toFixed(2));
  match.target = current.target ?? undefined;
  const ballsRemaining = current.overs_limit === undefined
    ? undefined
    : Math.max(0, current.overs_limit * 6 - current.legal_balls);
  match.requiredRunRate = current.target !== null && current.target !== undefined && ballsRemaining
    ? Math.max(0, current.target - current.runs) * 6 / ballsRemaining
    : undefined;
  match.currentSituation = current.target
    ? `${current.batting_team.name} batting · target ${current.target} · ${Math.max(0, current.target - current.runs)} needed${ballsRemaining ? ` from ${ballsRemaining} legal balls` : ''}.`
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
  cycleId?: string;
  inningsId?: string;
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
    cycleId: ball.cycle_id,
    inningsId: ball.innings_id,
    overNumber: `${over}.${number}`,
    result: mapBallResult(ball),
    runs: ball.total_runs,
    isWicket: wicket,
    commentary: `Delivery ${over}.${number}: ${ball.total_runs} total runs${wicket ? ' · wicket' : ''}.`,
    timestamp: 'timestamp' in ball ? ball.timestamp : ball.occurred_at,
  };
}
