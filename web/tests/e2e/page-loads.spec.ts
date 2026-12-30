import { test, expect } from '@playwright/test';

const PAGES = [
  { path: '/', name: 'Home' },
  { path: '/ideas', name: 'Ideas' },
  { path: '/concepts', name: 'Concepts' },
  { path: '/news', name: 'News' },
  { path: '/vision', name: 'Vision' },
  { path: '/people', name: 'People' },
  { path: '/feed', name: 'Feed' },
  { path: '/join', name: 'Join' },
  { path: '/breath', name: 'Breath' },
  { path: '/resonance', name: 'Resonance' },
];

// Extra headroom for pages that are slow under parallel test load.
test.describe.configure({ timeout: 90_000 });

for (const { path, name } of PAGES) {
  test(`${name} page loads`, async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    const response = await page.goto(path, {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    });
    expect(response?.status(), `HTTP status for ${path}`).toBeLessThan(400);

    // Wait for body to have content
    await expect(page.locator('body')).not.toBeEmpty();

    // No JavaScript errors
    expect(errors, `JS errors on ${path}: ${errors.join(', ')}`).toHaveLength(0);

    // Page has a title
    const title = await page.title();
    expect(title.length, `Empty title on ${path}`).toBeGreaterThan(0);
  });
}
