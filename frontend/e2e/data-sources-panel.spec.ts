/** The mock preview loads the real `preview_toolbar.js` and calls a data source the way a generated app does. */
import { type Page } from '@playwright/test';
import { test, expect } from './fixtures';
import { MOCK_CLIENT_CONFIG, MOCK_PROJECT, PROJECT_ID } from './mocks/data';

const SALES = {
  data_source_id: '12', name: 'Sales', module_path: 'src/dataSources/Sales.ts',
  package_updated_date: '2024-02-11T00:00:00.000',
  params: [{ cube_id: 'cube', name: 'region', label: 'Sales region', type: 'string', required: true, description: 'Where to look' }],
};
const USERS = { data_source_id: '7', name: 'Users', module_path: 'src/dataSources/Users.ts', package_updated_date: null, params: [] };

const PREVIEW_HTML = `<!doctype html><html><head>
<script src="/api/preview/preview_toolbar.js" defer></script></head><body>
<button id="again">Call again</button><button id="huge">Call with huge params</button><div id="out"></div>
<script type="module">
  const call = async (region = 'north') => {
    const res = await fetch('/api/data-source/12/run', { method: 'POST', body: JSON.stringify({ cube: { region } }) });
    const body = await res.json();
    document.getElementById('out').textContent = typeof body.data === 'string' ? body.data : JSON.stringify(body);
  };
  document.getElementById('again').onclick = () => call();
  document.getElementById('huge').onclick = () => call('x'.repeat(100001));
  call();
</script></body></html>`;

const SEEDED = {
  seedEvents: [
    { type: 'user_message', content: 'Build a sales app' },
    { type: 'action_complete' },
  ],
};

test.use({ mockOptions: SEEDED });

async function openPanel(
  page: Page,
  {
    usages = [] as { file: string; line: number }[],
    updates = [] as { data_source_id: string; updated_date: string }[],
    mockLogs = true,
    previewHtml = PREVIEW_HTML,
  } = {},
) {
  let sources = [SALES, USERS];
  // Unmocked, the 401 on a log flush drops the app to the sign-in page.
  if (mockLogs) await page.route('**/api/bi/events', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/api/preview/*/proxy/**', (route) =>
    route.fulfill({ contentType: 'text/html', body: previewHtml }),
  );
  await page.route('**/api/preview/preview_toolbar.js', (route) =>
    route.fulfill({ contentType: 'text/javascript', path: '../backend/src/flow44/static/preview_toolbar.js' }),
  );
  await page.route('**/api/data-source/12/run', (route) => route.fulfill({ json: { data: 'rows' } }));
  await page.route('**/api/projects/*/data-sources', (route) => route.fulfill({ json: sources }));
  await page.route('**/api/projects/*/data-sources/updates', (route) => route.fulfill({ json: updates }));
  await page.route('**/api/projects/*/data-sources/*/usages', (route) => route.fulfill({ json: usages }));
  await page.route('**/api/projects/*/data-sources/12', (route) => {
    sources = [USERS];
    return route.fulfill({ status: 204, body: '' });
  });

  await page.goto(`/#/project/${PROJECT_ID}`);
  const preview = page.frameLocator('[data-testid="preview-iframe"]');
  await expect(preview.locator('#out')).toHaveText('rows', { timeout: 15_000 });
  await page.getByRole('button', { name: 'Data Sources', exact: true }).click();
  const rows = page.getByTestId('data-source-row');
  await expect(rows).toHaveCount(2);
  return { rows, preview };
}

test.describe('Data Sources panel', () => {
  test('is the leftmost tab and shows the calls the preview makes', async ({ page }) => {
    const { rows, preview } = await openPanel(page);

    await expect(rows.first()).toContainText('Ran 1×');
    await expect(rows.last()).toContainText('Not run yet');
    await expect(rows.first()).toContainText('(12)');
    await preview.locator('#again').click();
    await expect(rows.first()).toContainText('Ran 2×');

    const history = page.getByTestId('data-source-history');
    const runs = history.getByTestId('data-source-run');
    await expect(history).toHaveText('Select a data source to see its recent runs');
    await rows.first().getByRole('button', { name: /Sales/ }).click();
    await expect(runs).toHaveCount(2);
    await expect(runs.first()).toContainText('Sales region"north"');
    await expect(runs.first()).toContainText('Succeeded');
    await history.getByRole('tab', { name: 'Info' }).click();
    await expect(runs).toHaveCount(0);
    const param = history.getByTestId('data-source-param');
    await expect(param).toContainText('Sales region');
    await expect(param).toContainText('Required');
    await expect(param).toContainText('Where to look');
    await history.getByRole('tab', { name: /^Recent runs/ }).click();
    expect((await history.boundingBox())!.x).toBeGreaterThan((await rows.first().boundingBox())!.x);

    await rows.last().click();
    await expect(history.getByRole('tab', { name: 'Info' })).toHaveAttribute('aria-selected', 'true');
    await expect(history.getByTestId('data-source-package-info')).toContainText('Last synced');
    await expect(history.getByTestId('data-source-package-info')).toContainText('Unknown');
    await expect(history.getByTestId('data-source-package-info')).toContainText('This data source takes no parameters');
    await history.getByRole('tab', { name: /^Recent runs/ }).click();
    await expect(history).toContainText('No runs since the preview loaded');
    await rows.first().getByRole('button', { name: /Sales/ }).click();
    await expect(runs).toHaveCount(2);

    const tabs = page.getByRole('button', { name: /^(Data Sources|Server|Console)$/ });
    await expect(tabs.first()).toHaveText('Data Sources');
  });

  test.describe('with view-only access', () => {
    test.use({ mockOptions: { ...SEEDED, projects: [{ ...MOCK_PROJECT, role: 'viewer' }] } });

    test('shows the runs, without the element picker', async ({ page }) => {
      const { rows, preview } = await openPanel(page, {
        previewHtml: PREVIEW_HTML.replace(' defer>', ' data-readonly defer>'),
      });
      await expect(rows.first()).toContainText('Ran 1×');
      await preview.locator('#again').click();
      await expect(rows.first()).toContainText('Ran 2×');

      await expect(preview.locator('buildapp-toolbar')).toHaveCount(0);
      await expect(rows.first().getByRole('button', { name: 'Adjust' })).toHaveCount(0);
      await expect(rows.first().getByRole('button', { name: 'Remove data source' })).toBeDisabled();
    });
  });

  test('switches to the runs when the data source runs, even from the info tab', async ({ page }) => {
    const { rows, preview } = await openPanel(page);
    await rows.first().getByRole('button', { name: /Sales/ }).click();
    const history = page.getByTestId('data-source-history');
    await history.getByRole('tab', { name: 'Info' }).click();
    await expect(history.getByTestId('data-source-package-info')).toBeVisible();

    await preview.locator('#again').click();

    await expect(history.getByTestId('data-source-run')).toHaveCount(2);
    await expect(history.getByRole('tab', { name: /^Recent runs/ })).toHaveAttribute('aria-selected', 'true');
  });

  test('links to the trace of a successful or failed run, only when it has a trace ID', async ({ page }) => {
    await page.route('**/api/config', (route) => route.fulfill({
      json: { ...MOCK_CLIENT_CONFIG, data_source_trace_url: 'https://flow.test/traces' },
    }));
    const { rows, preview } = await openPanel(page);
    await rows.first().getByRole('button', { name: /Sales/ }).click();
    const runs = page.getByTestId('data-source-run');
    const trace = page.getByRole('link', { name: 'Trace', exact: true });

    await page.route('**/api/data-source/12/run', (route) =>
      route.fulfill({ json: { data: { Orders: [{}] }, trace_id: 'trace-ok' } }));
    await preview.locator('#again').click();
    await runs.first().getByTestId('data-source-results-summary').click();
    await expect(trace).toHaveAttribute('href', 'https://flow.test/traces/trace-ok?context=buildapp');
    await page.keyboard.press('Escape');

    await page.route('**/api/data-source/12/run', (route) =>
      route.fulfill({ status: 502, json: { traceId: 'trace-failed', message: 'Boom' } }));
    await preview.locator('#again').click();
    await runs.first().getByRole('button', { name: 'View details' }).click();
    await expect(trace).toHaveAttribute('href', 'https://flow.test/traces/trace-failed?context=buildapp');
    await page.keyboard.press('Escape');

    await page.route('**/api/data-source/12/run', (route) =>
      route.fulfill({ json: { data: { Orders: [{}] }, trace_id: null } }));
    await preview.locator('#again').click();
    await runs.first().getByTestId('data-source-results-summary').click();
    await expect(page.getByTestId('data-source-results-window')).toBeVisible();
    await expect(trace).toHaveCount(0);
  });

  test('Adjust options add to the chat input without sending', async ({ page }) => {
    const { rows } = await openPanel(page);
    const input = page.getByTestId('chat-input');
    await input.fill('My draft');

    await rows.first().getByRole('button', { name: 'Adjust' }).click();
    await page.getByRole('button', { name: "This is running when it shouldn't" }).click();

    await expect(input).toHaveValue(
      'My draft\nThe "Sales" data source (src/dataSources/Sales.ts) is running when it shouldn\'t.',
    );
    await expect(input).toBeFocused();
    await expect(page.getByRole('button', { name: "This is running when it shouldn't" })).toBeHidden();
  });

  test('removes an unused data source after confirming', async ({ page }) => {
    const { rows } = await openPanel(page);

    await rows.first().getByRole('button', { name: 'Remove data source' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Remove', exact: true }).click();

    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(rows).toHaveCount(1);
  });

  test('blocks removal while in use and drafts a request to remove the usages', async ({ page }) => {
    const { rows } = await openPanel(page, { usages: [{ file: 'src/App.tsx', line: 3 }] });

    await rows.first().getByRole('button', { name: 'Remove data source' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('listitem')).toHaveText('src/App.tsx:3');
    await expect(dialog.getByRole('button', { name: 'Remove', exact: true })).toHaveCount(0);
    await dialog.getByRole('button', { name: 'Ask AI to remove usages' }).click();

    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId('chat-input')).toHaveValue(/It's used in: src\/App\.tsx:3\./);
    await expect(rows).toHaveCount(2);
  });

  test('opens and closes the drawer from its single bar', async ({ page }) => {
    await page.goto(`/#/project/${PROJECT_ID}`);
    const bar = page.getByTestId('bottom-drawer-bar');
    const tab = bar.getByRole('button', { name: 'Data Sources', exact: true });
    const open = bar.getByRole('button', { name: 'Open panel' });
    const close = bar.getByRole('button', { name: 'Close panel' });

    await expect(page.getByText('Data Sources', { exact: true })).toHaveCount(1);
    await tab.click();
    await tab.click();
    await close.click();
    await expect(open).toBeVisible();

    await open.press('Enter');
    await expect(close).toBeVisible();
    const box = (await bar.boundingBox())!;
    await bar.click({ position: { x: box.width - 20, y: box.height / 2 } });
    await expect(open).toBeVisible();
  });

  test('resizes the drawer by dragging its top edge', async ({ page }) => {
    await page.goto(`/#/project/${PROJECT_ID}`);
    const bar = page.getByTestId('bottom-drawer-bar');
    await bar.getByRole('button', { name: 'Data Sources', exact: true }).click();
    const handle = page.locator('[role="separator"][aria-orientation="vertical"]').last();
    const before = (await bar.boundingBox())!;
    const edge = (await handle.boundingBox())!;
    expect(edge.y).toBeLessThan(before.y);

    await page.mouse.move(edge.x + 300, edge.y + 2);
    await page.mouse.down();
    await page.mouse.move(edge.x + 300, edge.y - 98, { steps: 5 });
    await page.mouse.up();

    expect(before.y - (await bar.boundingBox())!.y).toBeCloseTo(100, -1);
    await expect(bar.getByRole('button', { name: 'Close panel' })).toBeVisible();
  });

  test('marks Sync only where the package is newer', async ({ page }) => {
    const { rows } = await openPanel(page, {
      updates: [{ data_source_id: '12', updated_date: '2024-03-01T00:00:00.000' }],
    });
    const sync = rows.first().getByRole('button', { name: 'Sync', exact: true });

    await expect(sync.getByTestId('data-source-update-dot')).toBeVisible();
    await expect(rows.first().getByTitle(/The package was updated on .*Sync to update your app/)).toBeVisible();
    await expect(rows.last().getByTestId('data-source-update-dot')).toHaveCount(0);
    await expect(rows.last().getByRole('button', { name: 'Sync', exact: true })).toBeVisible();

    await sync.click();

    await expect(page.getByTestId('chat-input')).toHaveValue(/^Sync the "Sales" data source/);
    await expect(page.getByTestId('data-source-chip')).toHaveText(['Sales']);
  });

  test('Sync fills the chat input and attaches the data source without sending', async ({ page }) => {
    const { rows } = await openPanel(page);
    const input = page.getByTestId('chat-input');
    await expect(rows.first().getByTestId('data-source-update-dot')).toHaveCount(0);

    // Clicking twice adds neither the text nor the attachment again.
    await rows.first().getByRole('button', { name: 'Sync', exact: true }).click();
    await rows.first().getByRole('button', { name: 'Sync', exact: true }).click();

    await expect(input).toHaveValue(
      'Sync the "Sales" data source (src/dataSources/Sales.ts) with the latest version of its package, ' +
        'and adjust the app if anything changed.',
    );
    await expect(input).toBeFocused();
    await expect(page.getByTestId('data-source-chip')).toHaveText(['Sales']);
    await expect(page.getByTestId('queued-messages')).toHaveCount(0);
  });

  test('copies exactly what a run sent', async ({ page, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
    const { rows } = await openPanel(page);
    await rows.first().click();
    const run = page.getByTestId('data-source-run').first();

    await run.getByRole('button', { name: 'Copy parameters' }).click();

    await expect(run.getByRole('button', { name: 'Copied' })).toBeVisible();
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied.replace(/\r\n/g, '\n')).toBe(JSON.stringify({ cube: { region: 'north' } }, null, 2));
  });

  test('says so when copying fails', async ({ page }) => {
    const { rows } = await openPanel(page);
    await rows.first().click();
    await page.evaluate(() => {
      navigator.clipboard.writeText = () => Promise.reject(new Error('blocked'));
    });
    const run = page.getByTestId('data-source-run').first();

    await run.getByRole('button', { name: 'Copy parameters' }).click();

    await expect(run.getByRole('button', { name: "Couldn't copy" })).toBeVisible();
  });

  test('does not offer to copy params the preview had to cut short', async ({ page }) => {
    const { rows, preview } = await openPanel(page);
    await rows.first().click();

    await preview.locator('#huge').click();

    const runs = page.getByTestId('data-source-run');
    await expect(runs).toHaveCount(2);
    await expect(runs.first().getByRole('button', { name: 'Copy parameters' })).toBeDisabled();
    await expect(runs.first().getByTitle(/too large to copy/)).toBeVisible();
    await expect(runs.last().getByRole('button', { name: 'Copy parameters' })).toBeEnabled();
  });

  test('sums up a run in one line and lists its queries in a window, empty ones first', async ({ page }) => {
    const { rows, preview } = await openPanel(page);
    await rows.first().click();
    const data = Object.fromEntries(
      Array.from({ length: 40 }, (_, i) => [`Query number ${i + 1}`, i === 29 ? [] : ['secret row', 'secret row']]),
    );
    await page.route('**/api/data-source/12/run', (route) => route.fulfill({ json: { data } }));

    await preview.locator('#again').click();

    await expect(preview.locator('#out')).toContainText('secret row');
    const run = page.getByTestId('data-source-run').first();
    const summary = run.getByTestId('data-source-results-summary');
    await expect(summary).toHaveText('40 queries·1 empty');
    await expect(run).not.toContainText('Query number');

    await summary.click();
    const results = page.getByTestId('data-source-results-window');
    const queries = results.locator('tbody tr');
    await expect(queries).toHaveCount(40);
    await expect(queries.first()).toHaveText('Query number 300');
    await expect(queries.nth(1)).toHaveText('Query number 12');
    await expect(results).not.toContainText('secret row');
    await expect(results).toBeInViewport({ ratio: 1 });
    await expect(results.getByRole('button', { name: /Failed/ })).toHaveCount(0);

    await results.getByRole('button', { name: 'Empty 1' }).click();
    await expect(queries).toHaveCount(1);
    await results.getByRole('button', { name: 'All 40' }).click();
    await results.getByRole('textbox', { name: 'Search queries…' }).fill('NUMBER 4');
    await expect(queries).toHaveText(['Query number 42', 'Query number 402']);
    await results.getByRole('textbox').fill('nothing like it');
    await expect(results).toContainText('No queries match');

    await page.keyboard.press('Escape');
    await expect(results).toHaveCount(0);
  });

  test("explains a failed package, by the status in its error rather than our backend's", async ({ page }) => {
    const { rows, preview } = await openPanel(page);
    await rows.first().click();
    const body = {
      traceId: 'trace-123', status: 429, errorType: 'RateLimitError', failureCauser: 'User', message: 'Slow down',
      errorEnrichment: {
        error: 'Quota used up',
        queriesErrors: [{ errorType: 'QueryExecutionError', message: 'Boom', errorEnrichment: { displayName: 'Orders' } }],
      },
    };
    await page.route('**/api/data-source/12/run', (route) => route.fulfill({ status: 502, json: body }));

    await preview.locator('#again').click();

    const run = page.getByTestId('data-source-run').first();
    await expect(run).toContainText('Failed · 429');
    await expect(run.getByTestId('data-source-error')).toContainText('Too many requests');
    await run.getByRole('button', { name: 'View details' }).click();
    const explorer = page.getByTestId('data-source-results-window');
    for (const shown of ['RateLimitError', 'Slow down', 'Quota used up', 'trace-123', 'Orders', 'Boom']) {
      await expect(explorer).toContainText(shown);
    }
  });

  test('lets you explore every field of each failed query', async ({ page, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
    const { rows, preview } = await openPanel(page);
    await rows.first().click();
    const stack = Array.from({ length: 3000 }, (_, i) => `    at step${i} (/srv/flapi/query-executor.js:${i}:17)`).join('\n');
    const forecast = {
      errorType: 'QueryExecutionError',
      message: 'Timed out after 30000ms',
      errorEnrichment: {
        displayName: 'Forecast',
        warehouse: 'analytics',
        userFriendlyError: { FriendlyErrorMessage: 'The forecast took too long', ExceptionString: stack },
      },
    };
    const data = {
      Orders: [{ id: 'secret row' }],
      Forecast: forecast,
      Returns: [],
      Notes: { error: 'secret value', message: 'secret value' },
      Revenue: { errorType: 'MissedQueryError', message: "invalid identifier 'REGION'", errorEnrichment: null },
    };
    await page.route('**/api/data-source/12/run', (route) => route.fulfill({ json: { data } }));

    await preview.locator('#again').click();

    const run = page.getByTestId('data-source-run').first();
    const summary = run.getByTestId('data-source-results-summary');
    await expect(summary).toHaveText('5 queries·1 failed·1 skipped·1 empty');
    await expect(run).toContainText('Partially failed');
    await expect(rows.first()).toContainText('Ran 2× · Partially failed');
    await summary.click();
    const results = page.getByTestId('data-source-results-window');
    await expect(results.locator('tbody tr')).toContainText(['Forecast', 'Revenue', 'Returns', 'Orders', 'Notes']);
    await expect(results.locator('tbody tr').first()).toContainText('The forecast took too long');
    await expect(results.locator('tbody tr').nth(1)).toContainText('Skipped');
    await expect(results).not.toContainText('secret');

    const explorer = results;
    await expect(results.getByRole('button', { name: /Forecast/ })).toHaveAttribute('aria-current', 'true');
    await expect(results.getByRole('heading', { name: 'Forecast' })).toBeVisible();
    await expect(explorer).toContainText('QueryExecutionError');
    await expect(explorer).toContainText('Timed out after 30000ms');
    await expect(explorer).toContainText('at step2999');
    await expect(explorer).not.toContainText('analytics');
    await explorer.getByRole('button', { name: 'Copy exception' }).click();
    await expect(explorer.getByRole('button', { name: 'Copied' })).toBeVisible();
    const copiedStack = await page.evaluate(() => navigator.clipboard.readText());
    expect(copiedStack.replace(/\r\n/g, '\n')).toBe(stack);

    await explorer.getByRole('button', { name: 'Copy error' }).click();
    await expect.poll(async () => JSON.parse(await page.evaluate(() => navigator.clipboard.readText()))).toEqual(forecast);

    await explorer.getByRole('button', { name: 'Raw' }).click();
    await expect(explorer.locator('pre')).toContainText('"warehouse": "analytics"');

    await explorer.getByRole('button', { name: /Revenue/ }).click();
    await expect(explorer.getByRole('heading', { name: 'Revenue' })).toBeVisible();
    await expect(explorer).toContainText("invalid identifier 'REGION'");
    await expect(explorer.getByRole('button', { name: 'Copy exception' })).toHaveCount(0);

    await expect(explorer.locator('tbody tr')).toHaveCount(5);

    await page.keyboard.press('Escape');
    await expect(explorer).toHaveCount(0);
  });

  test('logs the BI events, without any params', async ({ page, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
    const logged: { event: string; properties?: Record<string, unknown> }[] = [];
    await page.route('**/api/bi/events', (route) => {
      logged.push(...(route.request().postDataJSON() as typeof logged));
      return route.fulfill({ json: { status: 'ok' } });
    });
    const { rows } = await openPanel(page, {
      usages: [{ file: 'src/App.tsx', line: 3 }],
      updates: [{ data_source_id: '12', updated_date: '2024-03-01T00:00:00.000' }],
      mockLogs: false,
    });
    await expect(rows.first().getByTestId('data-source-update-dot')).toBeVisible();

    await rows.first().getByRole('button', { name: 'Sync', exact: true }).click();
    await rows.last().getByRole('button', { name: 'Sync', exact: true }).click();
    for (const issue of ["This isn't running when it should", "This is running when it shouldn't", 'The parameters this gets are wrong']) {
      await rows.first().getByRole('button', { name: 'Adjust' }).click();
      await page.getByRole('button', { name: issue }).click();
    }
    await rows.first().click();
    await page.getByTestId('data-source-run').first().getByRole('button', { name: 'Copy parameters' }).click();
    await rows.first().getByRole('button', { name: 'Remove data source' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Ask AI to remove usages' }).click();

    const ours = () =>
      logged.filter((entry) => entry.event.startsWith('data_source_')).map((e) => [e.event, e.properties]);
    await expect.poll(ours).toEqual([
      ['data_source_sync_clicked', { data_source_id: '12', update_available: true }],
      ['data_source_sync_clicked', { data_source_id: '7', update_available: false }],
      ['data_source_adjust_selected', { data_source_id: '12', issue: 'not_running' }],
      ['data_source_adjust_selected', { data_source_id: '12', issue: 'running_when_it_should_not' }],
      ['data_source_adjust_selected', { data_source_id: '12', issue: 'wrong_params' }],
      ['data_source_params_copied', { data_source_id: '12' }],
      ['data_source_usage_removal_requested', { data_source_id: '12', usage_count: 1 }],
    ]);
    expect(JSON.stringify(logged)).not.toContain('north');
  });
});
