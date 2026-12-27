import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  expect: { timeout: 10_000 },
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:5173",
    channel: process.env.PLAYWRIGHT_CHANNEL,
  },
});
