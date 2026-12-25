import { defineConfig, devices } from "@playwright/test";
import { existsSync, readdirSync } from "node:fs";
import { homedir } from "node:os";

// Use a cached headless shell when the matching browser build is not installed (no download needed).
const cache = `${homedir()}/Library/Caches/ms-playwright`;
const shell = existsSync(cache) ? readdirSync(cache).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse()
  .map((d) => `${cache}/${d}/chrome-headless-shell-mac-arm64/chrome-headless-shell`).find(existsSync) : undefined;
const launchOptions = process.env.PW_DEFAULT_BROWSER ? {} : shell ? { executablePath: shell } : {};

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 30_000,
  workers: 2,
  reporter: [["list"]],
  use: { trace: "off", launchOptions },
  projects: [
    { name: "nokey", testMatch: /nokey\.spec\.mjs/, use: { ...devices["Desktop Chrome"], launchOptions, baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:8816" } },
    { name: "live", testMatch: /live\.spec\.mjs/, use: { ...devices["Desktop Chrome"], launchOptions, baseURL: "http://127.0.0.1:8818" } },
  ],
  webServer: process.env.E2E_BASE_URL ? [] : [
    { command: "python3 tools/dev.py 8816", url: "http://127.0.0.1:8816/api/meta", reuseExistingServer: false,
      env: { NEBIUS_API_KEY: "" } },
    { command: "python3 tools/mock_tf.py 8817 tests/e2e/mock-reply.json", port: 8817, reuseExistingServer: false },
    { command: "python3 tools/dev.py 8818", url: "http://127.0.0.1:8818/api/meta", reuseExistingServer: false,
      env: { NEBIUS_API_KEY: "test-key", NEBIUS_DAILY_READS: "1000", NEBIUS_BASE_URL: "http://127.0.0.1:8817/v1/" } },
  ],
});
