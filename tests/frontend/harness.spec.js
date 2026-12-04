// Front-end layer: the harness loads and the fake hass answers C1 commands.
import { expect, test } from "@playwright/test";

test("fake hass answers a websocket command and records it", async ({ page }) => {
  await page.goto("/tests/frontend/harness.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  const result = await page.evaluate(async () => {
    const hass = window.createFakeHass({
      handlers: { "kodi_remote/entries": () => ({ entries: [] }) },
    });
    const answer = await hass.callWS({ type: "kodi_remote/entries" });
    return { answer, calls: hass.calls.length };
  });
  expect(result).toEqual({ answer: { entries: [] }, calls: 1 });
});
