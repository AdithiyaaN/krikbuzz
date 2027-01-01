import { expect, test, type Page } from '@playwright/test';

const home = { id: 'team-home', name: 'Home XI', short_name: 'HOM', logo_url: null };
const away = { id: 'team-away', name: 'Away XI', short_name: 'AWY', logo_url: null };
const user = {
  id: 'fan-1', username: 'LifecycleFan', email: 'fan@example.test', role: 'user' as const,
  is_active: true, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
};

function innings(id: string, cycleId: string, number: number, team: typeof home, opponent: typeof away, status: 'in_progress' | 'completed', runs: number, target: number | null) {
  const battingIds = [`${team.short_name}-BAT-01`, `${team.short_name}-BAT-02`, `${team.short_name}-BAT-03`];
  const active = status === 'in_progress';
  return {
    id, cycle_id: cycleId, innings_number: number, batting_team: team, bowling_team: opponent,
    runs, wickets: 0, legal_balls: number === 1 ? 1 : 0, overs: number === 1 ? '0.1' : '0.0',
    overs_limit: 1, target, status, striker_id: active ? battingIds[0] : null,
    non_striker_id: active ? battingIds[1] : null, current_bowler_id: `${opponent.short_name}-BOWL-01`,
    dismissed_batter_ids: [], yet_to_bat_ids: battingIds.slice(2),
    batters: Object.fromEntries(battingIds.map((id, index) => [id, {
      batter_id: id, runs: index === 0 ? runs : 0, balls_faced: index === 0 ? 1 : 0,
      fours: 0, sixes: 0, strike_rate: index === 0 ? runs * 100 : 0,
      status: index === 0 ? (active ? 'striker' : 'yet_to_bat') : index === 1 ? (active ? 'non_striker' : 'yet_to_bat') : 'yet_to_bat',
      dismissal_type: null, dismissed_by_bowler_id: null,
    }])),
    bowlers: { [`${opponent.short_name}-BOWL-01`]: {
      bowler_id: `${opponent.short_name}-BOWL-01`, legal_balls: 1, overs: '0.1', runs_conceded: runs,
      wickets: 0, economy: runs * 6,
    } },
    extras: { wides: 0, no_balls: 0, byes: 0, leg_byes: 0 }, run_rate: runs * 6,
  };
}

function details(scenario: 'first' | 'second' | 'completed' | 'new') {
  const cycleId = scenario === 'new' ? 'cycle-b' : 'cycle-a';
  const cycleNumber = scenario === 'new' ? 2 : 1;
  const one = innings(scenario === 'new' ? 'innings-b1' : 'innings-a1', cycleId, 1, home, away,
    scenario === 'first' || scenario === 'new' ? 'in_progress' : 'completed', 11, null);
  const two = innings('innings-a2', cycleId, 2, away, home,
    scenario === 'second' ? 'in_progress' : 'completed', 10, 12);
  const isNew = scenario === 'new';
  const current = scenario === 'first' || isNew ? one : two;
  const completed = scenario === 'completed';
  return {
    id: 'match-1', slug: 'demo', home_team: home, away_team: away,
    status: completed ? 'completed' : 'live', venue: 'Krikbuzz Ground', scheduled_start: '2026-01-01T00:00:00Z',
    current_innings: current,
    cycle: {
      id: cycleId, cycle_number: cycleNumber, status: completed ? 'completed' : 'running',
      result: completed ? 'Home XI won by 1 run' : null,
      started_at: '2026-01-01T00:00:00Z', completed_at: completed ? '2026-01-01T01:00:00Z' : null,
      innings: isNew ? [one] : scenario === 'first' ? [one] : [one, two],
    },
  };
}

async function emitState(page: Page, cycleId: string, cycleNumber: number, cycleStatus: 'running' | 'completed', inningsId: string, inningsNumber: number, matchStatus: 'live' | 'completed') {
  await page.evaluate(({ cycleId, cycleNumber, cycleStatus, inningsId, inningsNumber, matchStatus }) => {
    const bridge = window as typeof window & { __krikbuzzEmitState?: (value: unknown) => void };
    bridge.__krikbuzzEmitState?.({
      type: 'match.state', match_id: 'match-1', slug: 'demo', status: matchStatus, venue: 'Krikbuzz Ground',
      cycle: { id: cycleId, cycle_number: cycleNumber, status: cycleStatus, result: cycleStatus === 'completed' ? 'Home XI won by 1 run' : null, started_at: '2026-01-01T00:00:00Z', completed_at: cycleStatus === 'completed' ? '2026-01-01T01:00:00Z' : null },
      current_innings: { id: inningsId, cycle_id: cycleId, innings_number: inningsNumber, status: cycleStatus === 'completed' ? 'completed' : 'in_progress', batting_team: inningsNumber === 1 ? { id: 'team-home', name: 'Home XI', short_name: 'HOM' } : { id: 'team-away', name: 'Away XI', short_name: 'AWY' }, bowling_team: inningsNumber === 1 ? { id: 'team-away', name: 'Away XI', short_name: 'AWY' } : { id: 'team-home', name: 'Home XI', short_name: 'HOM' }, runs: inningsNumber === 1 ? 11 : 10, wickets: 0, legal_balls: 6, overs_limit: 1, target: inningsNumber === 2 ? 12 : null },
    });
  }, { cycleId, cycleNumber, cycleStatus, inningsId, inningsNumber, matchStatus });
}

test('batter roles, innings transitions and match completion are cycle-safe', async ({ page }) => {
  let scenario: 'first' | 'second' | 'completed' | 'new' = 'first';
  await page.route('**/api/auth/me', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(user) }));
  await page.route('**/api/auth/ws-ticket', route => route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ticket: 'single-use-test-ticket', expires_in: 30, token_type: 'websocket_ticket' }) }));
  await page.route('**/api/matches/match-1/balls**', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ match_id: 'match-1', since: 0, latest_seq: 0, next_since: null, has_more: false, balls: [] }) }));
  await page.route('**/api/matches/match-1', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(details(scenario)) }));
  await page.route('**/api/matches', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([{
    id: 'match-1', slug: 'demo', home_team: home, away_team: away, status: 'live', venue: 'Krikbuzz Ground',
    scheduled_start: '2026-01-01T00:00:00Z', current_innings: 1,
    current_score: { innings_number: 1, runs: 11, wickets: 0, legal_balls: 1, overs: '0.1' },
  }]) }));
  await page.addInitScript(() => {
    localStorage.setItem('krikbuzz.accessToken', 'mock-test-token');
    const bridge = window as typeof window & { __krikbuzzEmitState?: (value: unknown) => void; __krikbuzzSocket?: MockSocket };
    class MockSocket {
      static OPEN = 1;
      readyState = 0;
      onopen: ((event: Event) => void) | null = null;
      onmessage: ((event: MessageEvent) => void) | null = null;
      onclose: ((event: CloseEvent) => void) | null = null;
      onerror: ((event: Event) => void) | null = null;
      constructor(_url: string | URL, _protocols?: string | string[]) {
        bridge.__krikbuzzSocket = this;
        setTimeout(() => { this.readyState = MockSocket.OPEN; this.onopen?.(new Event('open')); }, 0);
      }
      close() { this.readyState = 3; this.onclose?.({ code: 1000, reason: 'closed' } as CloseEvent); }
      emit(value: unknown) { this.onmessage?.({ data: JSON.stringify(value) } as MessageEvent); }
    }
    bridge.__krikbuzzEmitState = value => bridge.__krikbuzzSocket?.emit(value);
    window.WebSocket = MockSocket as unknown as typeof WebSocket;
  });

  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: 'Open match centre' }).first().click();
  await expect(page.getByRole('heading', { name: 'At the crease' })).toBeVisible();
  await expect(page.getByText('On strike', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Non-striker', { exact: true }).first()).toBeVisible();

  scenario = 'second';
  await emitState(page, 'cycle-a', 1, 'running', 'innings-a2', 2, 'live');
  await expect(page.getByText(/INNINGS BREAK/)).toBeVisible();
  await expect(page.getByText(/Target 12/).first()).toBeVisible();

  scenario = 'completed';
  await emitState(page, 'cycle-a', 1, 'completed', 'innings-a2', 2, 'completed');
  const dialog = page.getByRole('dialog', { name: 'Match completed' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('Home XI won by 1 run')).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'View final scorecard' })).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(dialog.getByRole('button', { name: 'Dismiss' })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: 'View final scorecard' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Home XI won by 1 run' })).toBeVisible();
  await emitState(page, 'cycle-a', 1, 'completed', 'innings-a2', 2, 'completed');
  await expect(dialog).toHaveCount(0);

  scenario = 'completed';
  await page.getByRole('button', { name: 'Scores', exact: true }).click();
  await page.getByRole('button', { name: 'Open match centre' }).first().click();
  await expect(page.getByRole('heading', { name: 'Home XI won by 1 run' })).toBeVisible();
  await expect(dialog).toHaveCount(0);

  scenario = 'new';
  await emitState(page, 'cycle-b', 2, 'running', 'innings-b1', 1, 'live');
  await expect(page.getByText(/NEW MATCH · Cycle 2/)).toBeVisible();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Home XI won by 1 run' })).toHaveCount(0);
});

test('completed filter opens a persisted historical cycle scorecard', async ({ page }) => {
  page.on('pageerror', error => console.error('browser page error:', error.stack));
  const historical = details('completed');
  if (!historical.cycle) throw new Error('historical fixture requires a cycle');
  historical.cycle.id = 'cycle-archive';
  historical.cycle.cycle_number = 7;
  historical.cycle.innings.forEach(item => { item.cycle_id = 'cycle-archive'; });
  await page.route('**/api/matches', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([{
    id: 'match-1', slug: 'demo', home_team: home, away_team: away, status: 'live', venue: 'Krikbuzz Ground',
    scheduled_start: '2026-01-01T00:00:00Z', current_innings: 1,
    current_score: { innings_number: 1, runs: 11, wickets: 0, legal_balls: 1, overs: '0.1' },
  }]) }));
  await page.route('**/api/matches/cycles/completed**', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
    total: 1, limit: 20, offset: 0, has_more: false, cycles: [{
      id: 'cycle-archive', match_id: 'match-1', slug: 'demo', cycle_number: 7,
      result: 'Home XI won by 1 run', venue: 'Krikbuzz Ground', started_at: '2026-01-01T00:00:00Z', completed_at: '2026-01-01T01:00:00Z',
      home_team: home, away_team: away,
      innings: [
        { id: 'innings-archive-1', innings_number: 1, batting_team: home, runs: 11, wickets: 0, legal_balls: 6, overs: '1.0' },
        { id: 'innings-archive-2', innings_number: 2, batting_team: away, runs: 10, wickets: 0, legal_balls: 6, overs: '1.0' },
      ],
    }],
  }) }));
  await page.route('**/api/matches/match-1**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/balls')) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ match_id: 'match-1', since: 0, latest_seq: 0, next_since: null, has_more: false, balls: [] }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(historical) });
  });

  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: 'completed', exact: true }).click();
  const card = page.getByRole('button', { name: /View Home XI versus Away XI, completed cycle 7 scorecard/ });
  await expect(card).toBeVisible();
  await expect(card).toContainText('11/0 (1.0)');
  await expect(card).toContainText('10/0 (1.0)');
  await expect(card).toContainText('Home XI won by 1 run');
  await expect(card).toContainText('Krikbuzz Ground');
  await card.click();
  await expect(page.getByRole('heading', { name: 'Home XI won by 1 run' })).toBeVisible();
  await page.getByRole('tab', { name: 'Scorecard' }).click();
  await expect(page.getByRole('heading', { name: /Home XI · 11\/0/ })).toBeVisible();
  await expect(page.getByRole('heading', { name: /Away XI · 10\/0/ })).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});
