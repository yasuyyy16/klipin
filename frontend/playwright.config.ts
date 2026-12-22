import { existsSync } from "node:fs";
import path from "node:path";
import { defineConfig } from "@playwright/test";

const PORT = Number(process.env.KLIPIN_E2E_PORT ?? "8781");
const BASE_URL = `http://127.0.0.1:${PORT}`;

function resolvePython(): string {
  if (process.env.KLIPIN_E2E_PYTHON) return process.env.KLIPIN_E2E_PYTHON;
  const repoRoot = path.resolve(import.meta.dirname, "..");
  const winVenv = path.join(repoRoot, ".venv", "Scripts", "python.exe");
  if (existsSync(winVenv)) return `"${winVenv}"`;
  const posixVenv = path.join(repoRoot, ".venv", "bin", "python");
  if (existsSync(posixVenv)) return `"${posixVenv}"`;
  return process.platform === "win32" ? "python" : "python3";
}

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: {
    timeout: 30_000,
  },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: BASE_URL,
    viewport: { width: 1400, height: 900 },
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        browserName: "chromium",
        ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}),
      },
    },
  ],
  webServer: {
    command: `${resolvePython()} e2e/run_server.py`,
    url: `${BASE_URL}/`,
    timeout: 60_000,
    reuseExistingServer: false,
    env: {
      ...process.env,
      KLIPIN_E2E_PORT: String(PORT),
      KLIPIN_PROVIDERS: "fake",
    },
  },
});
