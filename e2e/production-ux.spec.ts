import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';

const viewports = [
  { name: 'mobile-390x844', width: 390, height: 844 },
  { name: 'mobile-430x932', width: 430, height: 932 },
  { name: 'tablet-768x1024', width: 768, height: 1024 },
  { name: 'desktop-1440x900', width: 1440, height: 900 },
];

async function openHome(page: Page) {
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'Scores & fixtures' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Open match centre' }).first()).toBeVisible();
}

async function expectNoDocumentOverflow(page: Page) {
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(dimensions.content, `document overflowed at ${dimensions.viewport}px`).toBeLessThanOrEqual(dimensions.viewport + 1);
}

test('guest discovery and responsive navigation work across requested viewports', async ({ page }, testInfo) => {
  const pageErrors: string[] = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 900 });
  await openHome(page);

  await expect(page.getByText(/Sign in for live ball updates/)).toBeVisible();
  await expect(page.getByText(/India/).first()).toBeVisible();
  await expect(page.getByText(/Australia/).first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('home-1440x900.png'), fullPage: true });

  await page.getByRole('button', { name: 'Open match centre' }).first().click();
  await expect(page.getByRole('heading', { name: /India.*Australia/ })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Recent deliveries' })).toBeVisible();
  await expectNoDocumentOverflow(page);
  await page.getByRole('tab', { name: 'Scorecard' }).click();
  await expect(page.getByRole('table', { name: /Batting scorecard/ })).toBeVisible();
  await expect(page.getByRole('table', { name: /Bowling figures/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('match-centre-scorecard-1440x900.png'), fullPage: true });

  const commentaryTab = page.getByRole('tab', { name: 'Live commentary' });
  await commentaryTab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('tab', { name: 'Scorecard' })).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('tab', { name: 'Statistics' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByText('Required rate')).toBeVisible();

  for (const viewport of viewports) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await openHome(page);
    await expectNoDocumentOverflow(page);
    if (viewport.width < 1280) {
      await expect(page.getByRole('navigation', { name: 'Mobile navigation' })).toBeVisible();
    } else {
      await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible();
    }
    await page.screenshot({ path: testInfo.outputPath(`${viewport.name}-home.png`), fullPage: true });
    await page.getByRole('button', { name: 'Open match centre' }).first().click();
    await expect(page.getByRole('heading', { name: /India.*Australia/ })).toBeVisible();
    await expectNoDocumentOverflow(page);
    await page.screenshot({ path: testInfo.outputPath(`${viewport.name}-match-centre.png`), fullPage: true });

    if (viewport.width < 1280) {
      await page.getByRole('navigation', { name: 'Mobile navigation' }).getByRole('button', { name: 'Chat' }).click();
      await expect(page.getByRole('heading', { name: 'Fan zone' })).toBeVisible();
      await expect(page.getByRole('textbox', { name: 'Chat message' })).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`${viewport.name}-chat.png`), fullPage: true });
      await page.getByRole('navigation', { name: 'Mobile navigation' }).getByRole('button', { name: 'Ask' }).click();
      await expect(page.getByRole('heading', { name: 'Ask the Match' })).toBeVisible();
      await expect(page.getByLabel('Ask a question about the match')).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`${viewport.name}-ask.png`), fullPage: true });
    }
  }

  expect(pageErrors, 'uncaught browser exceptions').toEqual([]);
});

test('empty and unavailable API states are communicated', async ({ page }) => {
  await page.route('**/api/matches', route => route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }));
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'No matches available' })).toBeVisible();

  await page.unroute('**/api/matches');
  await page.route('**/api/matches', route => route.abort());
  await page.reload({ waitUntil: 'commit', timeout: 20_000 });
  await expect(page.getByRole('alert')).toContainText('Could not reach the Krikbuzz API');
});

test('synthetic fan can authenticate, use live features and sign out', async ({ page, context }, testInfo) => {
  test.skip(process.env.E2E_ALLOW_PRODUCTION_WRITES !== '1', 'Requires explicit opt-in for one synthetic production account and bounded fan activity.');

  const existing = process.env.E2E_ACCOUNT_FILE
    ? JSON.parse(readFileSync(process.env.E2E_ACCOUNT_FILE, 'utf8')) as { username: string; email: string; password: string }
    : undefined;
  const id = randomUUID();
  const username = existing?.username ?? `krikbuzz_e2e_${id.slice(0, 8)}`;
  const email = existing?.email ?? `krikbuzz-e2e-${id}@example.com`;
  const password = existing?.password ?? `Krikbuzz-${id.slice(0, 12)}-Q7!`;
  const receivedBallSequences = new Set<number>();
  const receivedBallSequenceOrder: number[] = [];
  let websocketConnections = 0;
  let marketRequests = 0;
  const pageErrors: string[] = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  page.on('request', request => {
    if (request.url().includes('/predictions/markets')) marketRequests += 1;
  });
  await page.addInitScript(() => {
    const NativeWebSocket = window.WebSocket;
    const sockets: WebSocket[] = [];
    const TrackedWebSocket = function (url: string | URL, protocols?: string | string[]) {
      const socket = protocols === undefined ? new NativeWebSocket(url) : new NativeWebSocket(url, protocols);
      sockets.push(socket);
      return socket;
    };
    Object.setPrototypeOf(TrackedWebSocket, NativeWebSocket);
    TrackedWebSocket.prototype = NativeWebSocket.prototype;
    Object.defineProperty(window, 'WebSocket', { value: TrackedWebSocket });
    Object.defineProperty(window, '__krikbuzzE2ESockets', { value: sockets });
  });
  page.on('websocket', socket => {
    if (!socket.url().includes('/ws?')) return;
    websocketConnections += 1;
    socket.on('framereceived', frame => {
      try {
        const payload = typeof frame.payload === 'string' ? JSON.parse(frame.payload) as unknown : JSON.parse(frame.payload.toString()) as unknown;
        const values = Array.isArray(payload) ? payload : [payload];
        for (const value of values) {
          if (typeof value === 'object' && value !== null && 'type' in value && value.type === 'ball' && 'seq' in value && typeof value.seq === 'number') {
            receivedBallSequences.add(value.seq);
            receivedBallSequenceOrder.push(value.seq);
          }
        }
      } catch {
        // Ignore non-JSON WebSocket frames; the app validates event payloads itself.
      }
    });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await openHome(page);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  const emailField = page.getByLabel('Email address');
  await expect(emailField).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  if (existing) {
    await page.getByLabel('Email address').fill(email);
    await page.getByLabel('Password').fill(password);
    await page.getByRole('dialog').getByRole('button', { name: 'Sign in', exact: true }).click();
  } else {
    await page.getByRole('button', { name: 'New to Krikbuzz? Create an account' }).click();
    await page.getByLabel('Username').fill(username);
    await page.getByLabel('Email address').fill(email);
    await page.getByLabel('Password').fill(password);
    await page.getByRole('button', { name: 'Create account' }).click();
  }
  await expect(page.getByRole('button', { name: `Open ${username} profile` })).toBeVisible({ timeout: 20_000 });

  await page.reload({ waitUntil: 'commit', timeout: 20_000 });
  await expect(page.getByRole('button', { name: `Open ${username} profile` })).toBeVisible({ timeout: 20_000 });
  await page.screenshot({ path: testInfo.outputPath('authenticated-home.png'), fullPage: true });

  await page.getByRole('button', { name: `Open ${username} profile` }).click();
  await expect(page.getByRole('heading', { name: 'Fan profile' })).toBeVisible();
  await expect(page.getByRole('heading', { name: username, exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password').fill('Definitely-wrong-Q7!');
  await page.getByRole('dialog').getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await page.getByLabel('Password').fill(password);
  await page.getByRole('dialog').getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('button', { name: `Open ${username} profile` })).toBeVisible({ timeout: 20_000 });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('button', { name: `Open ${username} profile` })).toBeVisible({ timeout: 20_000 });

  await page.getByRole('button', { name: 'Open match centre' }).first().click();
  if (process.env.E2E_SKIP_WEBSOCKET !== '1') {
    await expect(page.getByText('LIVE DATA CONNECTED')).toBeVisible({ timeout: 25_000 });
    await expect.poll(() => websocketConnections, { timeout: 15_000 }).toBeGreaterThan(0);
    await expect.poll(() => receivedBallSequences.size, { timeout: 15_000 }).toBeGreaterThan(0);
    expect(receivedBallSequenceOrder).toEqual([...receivedBallSequenceOrder].sort((left, right) => left - right));
  } else {
    await expect(page.getByRole('heading', { name: 'Recent deliveries' })).toBeVisible();
  }
  await page.screenshot({ path: testInfo.outputPath('authenticated-match-centre.png'), fullPage: true });

  if (process.env.E2E_SKIP_WEBSOCKET !== '1') {
    const connectionsBeforeReconnect = websocketConnections;
    await context.setOffline(true);
    await page.evaluate(() => {
      const sockets = (window as unknown as { __krikbuzzE2ESockets: WebSocket[] }).__krikbuzzE2ESockets;
      sockets.filter(socket => socket.readyState === WebSocket.OPEN).at(-1)?.close();
    });
    await context.setOffline(false);
    await expect.poll(() => websocketConnections, { timeout: 30_000 }).toBeGreaterThan(connectionsBeforeReconnect);
    await expect(page.getByText('LIVE DATA CONNECTED')).toBeVisible({ timeout: 30_000 });
  }

  await page.getByRole('button', { name: 'Predictions', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Predict the next passage' })).toBeVisible();
  const marketLabel = page.getByText(/Over \d+ · (Open|Locked|Settled)/).first();
  await expect(marketLabel).toBeVisible({ timeout: 12_000 });
  const marketText = await marketLabel.innerText();
  await expect(page.getByText(/Loading live market/)).toHaveCount(0);
  await page.waitForTimeout(4_000);
  expect(marketRequests, 'market endpoint should not be fetched on every ball').toBeLessThanOrEqual(2);
  if (marketText.includes('Open')) {
    await page.getByRole('button', { name: /0–5/ }).click();
    await page.getByRole('button', { name: 'Lock in prediction' }).click();
    await expect(page.getByRole('status')).toContainText('Prediction locked in');
  }
  await page.screenshot({ path: testInfo.outputPath('predictions-market.png'), fullPage: true });

  await page.getByRole('button', { name: 'Leaderboard', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Fan leaderboard' })).toBeVisible();
  await expect(page.getByText(/Loading rankings/)).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('leaderboard.png'), fullPage: true });

  await page.getByRole('button', { name: 'Fan zone', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Fan zone' })).toBeVisible();
  const chatMessage = `[UX E2E ${id.slice(0, 8)}] production chat smoke test`;
  await page.getByRole('textbox', { name: 'Chat message' }).fill(chatMessage);
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByText(chatMessage, { exact: true })).toBeVisible({ timeout: 15_000 });
  await page.screenshot({ path: testInfo.outputPath('chat.png'), fullPage: true });

  await page.getByRole('button', { name: 'Ask the Match', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Ask the Match' })).toBeVisible();
  await page.getByLabel('Ask a question about the match').fill('What is the current score and how many overs have been bowled?');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByText(/openai_compatible.*openai\/gpt-oss-20b/)).toBeVisible({ timeout: 45_000 });
  await page.screenshot({ path: testInfo.outputPath('ask-match-groq.png'), fullPage: true });

  await page.getByRole('button', { name: `Open ${username} profile` }).click();
  await expect(page.getByRole('heading', { name: 'Fan profile' })).toBeVisible();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
  await expect(page.getByText(/Sign in for live ball updates/)).toBeVisible();
  expect(pageErrors, 'uncaught browser exceptions').toEqual([]);
  if (process.env.E2E_SKIP_WEBSOCKET !== '1') expect(websocketConnections).toBeGreaterThan(0);
});
