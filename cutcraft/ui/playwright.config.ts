import { defineConfig } from '@playwright/test';

// Smoke e2e against the running dev stack (Vite on 5173 proxying to backend 8787).
// Start both first: cutcraft serve + npm run dev (see start-*.bat helpers in Temp during development).
export default defineConfig({
  testDir: './e2e',
  workers: 1,
  timeout: 180_000,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    headless: true,
  },
  projects: [{ name: 'chromium' }],
});
