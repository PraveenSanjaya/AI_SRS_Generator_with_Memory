import { defineConfig } from "@playwright/test";

// Expects the API on :8000 (APP_ENV=development, AUTH_MODE=local, mock AI) and the Vite dev server on :5173.
export default defineConfig({
  testDir: "./specs",
  timeout: 90_000,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173", trace: "retain-on-failure", acceptDownloads: true },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
