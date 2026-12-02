// Browser tests of the cards and the dashboard against a fake Home Assistant (fake-hass.js).
// serve.mjs serves the repository root on 127.0.0.1, so www/ files load as ES modules.
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.KODI_TEST_PORT || 8765);

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.js",
  fullyParallel: true,
  reporter: process.env.CI ? "list" : "line",
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  projects: [
    { name: "phone", use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 } } },
  ],
  webServer: {
    command: `node serve.mjs ${PORT}`,
    url: `http://127.0.0.1:${PORT}/tests/frontend/harness.html`,
    reuseExistingServer: !process.env.CI,
  },
});
