import { defineConfig } from '@playwright/test';

/**
 * Browser smoke tests. They need a running InvenTree with the demo dataset
 * and this plugin active (see the README, "Develop").
 * Point INVENTREE_URL at it; the default is the local Docker stack.
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 90_000,
  retries: 0,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.INVENTREE_URL ?? 'http://localhost',
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure'
  }
});
