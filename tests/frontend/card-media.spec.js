// Browser tests of <kodi-media-card> against the fake hass (390 x 844). Screenshots go to screenshots-out/.
import { expect, test } from "@playwright/test";

const SHOTS = "screenshots-out";
const shot = (page, name) => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });

async function mount(page, kind, { extra, dark = false, config } = {}) {
  await page.goto("/tests/frontend/card.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(
    ([k, e, d, c]) => {
      const extra = { ...e };
      if (extra.item) extra.item = window.fixtures.item(extra.item);
      return window.mountCard({ state: window.fixtures.kodiState(k, extra), dark: d, config: c });
    },
    [kind, extra || {}, dark, config || {}],
  );
  await expect(page.locator("kodi-media-card .kmc-card")).toBeVisible();
}

const controlCalls = (page) =>
  page.evaluate(() => window.hass.calls.filter((c) => c.type === "kodi_remote/control").map(({ action, value, device_id }) => ({ action, value, device_id })));

const noOverflow = (page) =>
  page.evaluate(() => {
    const c = document.querySelector("kodi-media-card");
    const card = c.shadowRoot.querySelector(".kmc-card");
    const pane = c.shadowRoot.querySelector(".kmc-pane");
    return {
      page: document.documentElement.scrollWidth <= window.innerWidth,
      card: card.scrollWidth <= card.clientWidth,
      pane: pane.scrollWidth <= pane.clientWidth,
    };
  });

test("playing: title, tech badges, progress clock, no overflow", async ({ page }) => {
  await mount(page, "playing");
  const c = page.locator("kodi-media-card");
  await expect(c.locator(".kc-now-title")).toHaveText("The Odyssey");
  await expect(c.locator(".kmc-state")).toHaveText("Playing · Jellyfin");
  await expect(c.locator(".kc-now-tech")).toContainText("4K");
  await expect(c.locator(".kc-now-tech")).toContainText("Dolby Vision");
  await expect(c.locator(".kc-now-tech")).toContainText("DTS-HD MA 5.1");
  await expect(c.locator("[data-act=play_pause]")).toHaveAttribute("aria-label", "Pause");
  const first = await c.locator(".kc-now-pos").textContent();
  expect(first).toMatch(/^30:4\d$/);
  await expect(c.locator(".kc-now-rem")).toContainText(/^-2:29:\d\d · ends \d\d:\d\d$/);
  await expect.poll(async () => c.locator(".kc-now-pos").textContent(), { timeout: 4000 }).not.toBe(first);
  expect(await noOverflow(page)).toEqual({ page: true, card: true, pane: true });
  const box = await c.locator(".kmc-pane").evaluate((p) => p.scrollHeight <= p.clientHeight);
  expect(box).toBe(true); // Playing fits without scrolling
  await shot(page, "media-playing-light");
});

test("playing, dark theme", async ({ page }) => {
  await mount(page, "playing", { dark: true });
  await expect(page.locator("kodi-media-card .kc-now-title")).toBeVisible();
  await shot(page, "media-playing-dark");
});

test("paused: play button, the clock stands still", async ({ page }) => {
  await mount(page, "paused");
  const c = page.locator("kodi-media-card");
  await expect(c.locator(".kmc-state")).toHaveText("Paused · Jellyfin");
  await expect(c.locator("[data-act=play_pause]")).toHaveAttribute("aria-label", "Play");
  const t = await c.locator(".kc-now-pos").textContent();
  await page.waitForTimeout(1200);
  expect(await c.locator(".kc-now-pos").textContent()).toBe(t);
  await expect(c.locator(".kc-now-rem")).not.toContainText("ends");
  await shot(page, "media-paused-light");
});

test("idle: nothing playing, volume stays", async ({ page }) => {
  await mount(page, "idle");
  const c = page.locator("kodi-media-card");
  await expect(c.locator(".kmc-state")).toHaveText("Idle");
  await expect(c.locator(".kc-now-idle")).toContainText("Nothing is playing");
  await expect(c.locator(".kc-now-sl")).toBeVisible();
  await expect(c.locator(".kc-streams-audio")).toHaveCount(0);
  await shot(page, "media-idle-light");
});

test("off: a note, dimmed card, power button usable", async ({ page }) => {
  await mount(page, "off");
  const c = page.locator("kodi-media-card");
  await expect(c.locator(".kmc-state")).toHaveText("Off · not reachable");
  await expect(c.locator(".kmc-off")).toContainText("not reachable");
  await c.locator("[data-act=power]").click();
  const calls = await page.evaluate(() => window.hass.calls.filter((x) => x.type === "call_service"));
  expect(calls).toEqual([{ type: "call_service", domain: "media_player", service: "turn_on", data: { entity_id: "media_player.living_room_kodi" } }]);
  await shot(page, "media-off-light");
});

test("transport, seek and volume send the C1 control actions to the box", async ({ page }) => {
  await mount(page, "playing");
  const c = page.locator("kodi-media-card");
  await c.locator("[data-act=play_pause]").click();
  await c.locator("[data-act=fwd30]").click();
  await c.locator("[data-act=back10]").click();
  await c.locator("[data-act=next]").click();
  await c.locator("[data-act=mute]").click();
  await c.locator(".kc-now-sl").click({ position: { x: 50, y: 20 } });
  await c.locator(".kc-now-trk").click();
  const calls = await controlCalls(page);
  const d = "dev1";
  expect(calls.slice(0, 5)).toEqual([
    { action: "play_pause", value: undefined, device_id: d },
    { action: "seek", value: { seconds: 30 }, device_id: d },
    { action: "seek", value: { seconds: -10 }, device_id: d },
    { action: "next", value: undefined, device_id: d },
    { action: "mute", value: undefined, device_id: d },
  ]);
  const vol = calls.find((x) => x.action === "volume_set");
  expect(vol.value).toBeGreaterThan(10);
  expect(vol.value).toBeLessThan(40);
  const seek = calls.find((x) => x.action === "seek" && x.value.position !== undefined);
  expect(Math.abs(seek.value.position - 5400)).toBeLessThan(600);
});

test("audio and subtitle choice are one tap each", async ({ page }) => {
  await mount(page, "playing");
  const c = page.locator("kodi-media-card");
  const audio = c.locator(".kc-streams-audio");
  await expect(audio.locator("button[data-act=audio]")).toHaveCount(2);
  await expect(audio.locator("button[aria-pressed=true]")).toContainText("English");
  await expect(audio.locator("button[aria-pressed=true]")).toContainText("DTS-HD MA 5.1");
  await audio.locator("button[data-index='1']").click();
  const subs = c.locator(".kc-streams-subs");
  await expect(subs.locator("button[aria-pressed=true]")).toContainText("Arabic");
  await subs.locator("button[data-act=subs-off]").click();
  await subs.locator("button[data-act=subtitle]").nth(1).click();
  expect((await controlCalls(page)).map((x) => [x.action, x.value])).toEqual([
    ["audio_stream", 1],
    ["subtitles_on", false],
    ["subtitle", 3],
  ]);
  // a new state from Kodi moves the selection
  await page.evaluate(() => {
    window.hass.push("kodi_remote/subscribe", { state: window.fixtures.kodiState("playing", { current_audio: 1, subtitles_on: false }) });
  });
  await expect(audio.locator("button[aria-pressed=true]")).toContainText("Arabic");
  await expect(subs.locator("button[aria-pressed=true]")).toHaveText("Off");
});

test("Tracks tab lists every stream as a radio list", async ({ page }) => {
  await mount(page, "playing");
  const c = page.locator("kodi-media-card");
  await c.locator(".kc-streams-audio .link").click();
  await expect(c.locator("[role=tab][aria-selected=true]")).toHaveText("Tracks");
  await expect(c.locator(".kc-streams-audio-list [role=radio]")).toHaveCount(4);
  await expect(c.locator(".kc-streams-subs-list [role=radio]")).toHaveCount(5);
  await expect(c.locator(".kc-streams-subs-list [role=radio]").nth(2)).toContainText("English · SDH");
  await expect(c.locator(".kc-streams-subs-list [role=radio]").nth(4)).toContainText("French · forced");
  await c.locator(".kc-streams-audio-list [role=radio]").nth(2).click();
  expect((await controlCalls(page)).at(-1)).toEqual({ action: "audio_stream", value: 2, device_id: "dev1" });
  expect(await noOverflow(page)).toEqual({ page: true, card: true, pane: true });
  await shot(page, "media-tracks-light");
});

test("subtitle search: results from every add-on, pick one, loaded at once", async ({ page }) => {
  await mount(page, "playing");
  const c = page.locator("kodi-media-card");
  await c.locator("[data-act=find-subs]").first().click();
  const sheet = c.locator("dialog.kc-streams-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet.locator(".kc-streams-results .ks-li")).toHaveCount(3);
  await expect(sheet.locator(".kc-streams-status")).toContainText("OpenSubtitles.com: 2 found");
  await expect(sheet.locator(".kc-streams-status")).toContainText("Subscene+: 1 found");
  await expect(sheet.locator(".kc-streams-status")).toContainText("OpenSubtitles.org: timed out");
  await shot(page, "media-subtitle-search-light");
  await sheet.locator("[data-act=subs-filter][data-lang=Arabic]").click();
  await expect(sheet.locator(".kc-streams-results .ks-li")).toHaveCount(1);
  await sheet.locator("[data-act=subs-load]").click();
  await expect(sheet).toBeHidden();
  const calls = await page.evaluate(() => window.hass.calls.filter((x) => x.type.startsWith("kodi_remote/subtitles")));
  expect(calls.map((x) => x.type)).toEqual(["kodi_remote/subtitles/search", "kodi_remote/subtitles/load"]);
  expect(calls[1].download).toContain("id=1&language=ar");
  expect(calls[1].device_id).toBe("dev1");
});

test("subtitle search: an error says why and can be retried", async ({ page }) => {
  await mount(page, "playing");
  await page.evaluate(() => {
    window.hass.callWS = async (msg) => {
      window.hass.calls.push(msg);
      throw { code: "not_supported", message: "No subtitle add-on is installed" };
    };
  });
  const c = page.locator("kodi-media-card");
  await c.locator("[data-act=find-subs]").first().click();
  await expect(c.locator(".kc-streams-error")).toContainText("No subtitle add-on is installed");
  await shot(page, "media-subtitle-search-error-light");
  await c.locator("[data-act=retry-subs]").click();
  await expect(c.locator(".kc-streams-error")).toBeVisible();
  await c.locator("[data-act=subs-close]").click();
  await expect(c.locator("dialog.kc-streams-sheet")).toBeHidden();
});

test("long and Arabic titles at 360 px wide", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 844 });
  await mount(page, "playing", {
    extra: { item: { title: "قصص الأنبياء: الحلقة الأولى من السلسلة الطويلة جدا جدا جدا", subtitle: "S01E02 · خواطر" } },
  });
  const c = page.locator("kodi-media-card");
  await expect(c.locator(".kc-now-title")).toHaveAttribute("dir", "auto");
  expect(await noOverflow(page)).toEqual({ page: true, card: true, pane: true });
  await shot(page, "media-arabic-360-light");
});

test("the card is tied to one box through its entity", async ({ page }) => {
  await mount(page, "playing");
  const subscribed = await page.evaluate(() => window.hass.calls.find((x) => x.type === "kodi_remote/subscribe"));
  expect(subscribed).toEqual({ type: "kodi_remote/subscribe", device_id: "dev1" });
  await page.goto("/tests/frontend/card.html");
  await page.evaluate(() => window.mountCard({ state: null, config: { entity: "media_player.other" } }));
  await expect(page.locator("kodi-media-card .ks-note.error")).toContainText("is not a Kodi Remote player");
});
