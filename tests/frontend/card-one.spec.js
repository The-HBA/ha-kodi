// Browser tests of <kodi-card> (both layouts, narrow and wide) against the fake hass. Screenshots go to screenshots-out/.
import { expect, test } from "@playwright/test";

const SHOTS = "screenshots-out";
const shot = (page, name) => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const KEYBOARD = { title: "Enter search string", type: "keyboard", value: "" };

async function mount(page, kind = "playing", { dark = false, config = {}, width = 0, size, keyboard = null, name } = {}) {
  if (size) await page.setViewportSize({ width: size[0], height: size[1] });
  await page.goto("/tests/frontend/card-one.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(
    ([k, d, c, w, kb, n]) => window.mountCard({ state: { ...window.fixtures.kodiState(k), keyboard: kb }, dark: d, config: c, width: w, name: n }),
    [kind, dark, config, width, keyboard, name],
  );
  await expect(page.locator("kodi-card .kk-card")).toBeVisible();
}

const push = (page, kind, extra = {}) =>
  page.evaluate(([k, e]) => window.hass.push("kodi/subscribe", { state: { ...window.fixtures.kodiState(k), ...e } }), [kind, extra]);

const calls = (page, type) => page.evaluate((t) => window.hass.calls.filter((c) => c.type === t), type);
const controls = (page) => calls(page, "kodi/control").then((l) => l.map(({ action, value }) => ({ action, value })));

// The card is the fixed height, nothing leaves the page, and no control sticks out of the card or its scroll pane.
const fits = (page, height) =>
  page.evaluate((h) => {
    const host = document.querySelector("kodi-card");
    const card = host.shadowRoot.querySelector(".kk-card");
    const box = card.getBoundingClientRect();
    const bad = [];
    for (const el of card.querySelectorAll("button, input")) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      if (el.closest("[hidden]") || el.closest(".ks-row") || getComputedStyle(el).display === "none") continue;
      const pane = el.closest(".kk-pane, .kc-search-scroll");
      const clip = pane ? pane.getBoundingClientRect() : box;
      const scrolls = pane && pane.scrollHeight > pane.clientHeight + 1;
      if (r.left < box.left - 1 || r.right > box.right + 1 || r.bottom > box.bottom + 1 || r.top < box.top - 1) bad.push(`${el.dataset.btn || el.dataset.key || el.className} outside card`);
      else if (!scrolls && (r.bottom > clip.bottom + 1 || r.top < clip.top - 1)) bad.push(`${el.dataset.btn || el.dataset.key || el.className} outside pane`);
    }
    return {
      height: Math.round(box.height),
      expect: h,
      noPageOverflow: document.documentElement.scrollWidth <= window.innerWidth && document.documentElement.scrollHeight <= window.innerHeight + 1,
      bad,
    };
  }, height);

const noScroll = (page, selector) =>
  page.evaluate((s) => {
    const el = document.querySelector("kodi-card").shadowRoot.querySelector(s);
    return el.scrollHeight <= el.clientHeight + 1;
  }, selector);

test("Two faces, Remote face while playing: strip, pins, D-pad, keys, volume and dock fit 390 x 844", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-head .name span")).toHaveText("Playing · Jellyfin");
  await expect(c.locator(".kk-strip-main b")).toHaveText("The Odyssey");
  await expect(c.locator(".kk-p-remote .ks-short button")).toHaveCount(6);
  await expect(c.locator(".kk-pin")).toBeVisible();
  await expect(c.locator(".ks-pad button")).toHaveCount(5);
  await expect(c.locator(".kk-keys3 button")).toHaveText(["Player", "Subtitles", "Stop"]);
  await expect(c.locator(".kk-vol .val")).toHaveText("80 %");
  await expect(c.locator(".kk-dock button")).toHaveText(["Keyboard", "Back", "Home", "Info", "Menu"]);
  expect(await fits(page, 664)).toEqual({ height: 664, expect: 664, noPageOverflow: true, bad: [] });
    expect(await noScroll(page, ".kk-p-remote")).toBe(true);
  for (const b of await c.locator("button:visible").all()) expect((await b.boundingBox()).height).toBeGreaterThanOrEqual(40);
  await shot(page, "one-faces-remote-light");
});

test("Two faces: playback starts, the Now face shows by itself; the back arrow returns; stop returns to the remote", async ({ page }) => {
  await mount(page, "idle");
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-strip-t b")).toHaveText("Resume Aladdin");
  await expect(c.locator(".kk-head .icon")).toBeVisible();
  await push(page, "playing");
  await expect(c.locator(".kc-now-title")).toHaveText("The Odyssey");
  await expect(c.locator(".kk-back")).toBeVisible();
  await expect(c.locator(".kk-back")).toHaveAttribute("aria-label", "Back to Remote");
  expect((await c.locator(".kk-back").boundingBox()).x).toBeLessThan(40);
  expect(await fits(page, 664)).toMatchObject({ bad: [], noPageOverflow: true });
  expect(await noScroll(page, ".kk-p-now")).toBe(true);
  await shot(page, "one-faces-now-light");
  await c.locator(".kk-back").click();
  await expect(c.locator(".kk-strip-main")).toBeVisible();
  await expect(c.locator(".kk-head .icon")).toBeVisible();
  await push(page, "idle");
  await push(page, "playing");
  await expect(c.locator(".kc-now-title")).toBeVisible();
  await push(page, "idle");
  await expect(c.locator(".kk-strip-t b")).toHaveText("Resume Aladdin");
});

test("auto_switch false keeps the screen", async ({ page }) => {
  await mount(page, "idle", { config: { auto_switch: false } });
  const c = page.locator("kodi-card");
  await push(page, "playing");
  await expect(c.locator(".kk-strip-main b")).toHaveText("The Odyssey");
  await expect(c.locator(".kc-now-title")).toBeHidden();
  await c.locator(".kk-strip-main").click();
  await expect(c.locator(".kc-now-title")).toBeVisible();
});

test("Now face: transport, tracks, streams and volume send their actions", async ({ page }) => {
  await mount(page, "playing");
  const c = page.locator("kodi-card");
  await expect(c.locator(".kc-now-title")).toHaveText("The Odyssey");
  await expect(c.locator(".kc-now-tech .ks-badge")).toHaveCount(3);
  await c.locator("[data-act=play_pause]").first().click();
  await c.locator("[data-act=fwd30]").click();
  await c.locator(".ks-seg [data-act=audio][data-index='1']").click();
  await c.locator(".ks-seg [data-act=subs-off]").click();
  await c.locator(".kc-now-vol [data-act=volume_up]").click();
  expect(await controls(page)).toEqual([
    { action: "play_pause", value: undefined },
    { action: "seek", value: { seconds: 30 } },
    { action: "audio_stream", value: 1 },
    { action: "subtitles_on", value: false },
    { action: "volume_up", value: undefined },
  ]);
  // "All" opens the tracks list; the back arrow returns to Now
  await c.locator(".kk-audio-all, [data-act=tab-tracks]").first().click();
  await expect(c.locator(".kk-tracks")).toBeVisible();
  await expect(c.locator(".kk-back")).toHaveAttribute("aria-label", "Back to Now");
  await c.locator(".kk-back").click();
  await expect(c.locator(".kc-now-title")).toBeVisible();
});

test("the dock, the keys and the pins send what they say", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false } });
  const c = page.locator("kodi-card");
  for (const key of ["back", "home", "info", "context_menu"]) await c.locator(`.kk-dock [data-key=${key}]`).click();
  for (const key of ["up", "down", "left", "right", "select", "osd", "mute", "volume_down", "volume_up"]) await c.locator(`.kk-p-remote [data-key=${key}]`).click();
  await c.locator(".kk-keys3 [data-btn=subtitles]").click();
  await c.locator(".kk-keys3 [data-btn=stop]").click();
  await c.locator(".ks-short button").nth(0).click();
  const list = await controls(page);
  expect(list.map((x) => x.action)).toEqual([
    "back", "home", "info", "context_menu", "up", "down", "left", "right", "select", "osd", "mute", "volume_down", "volume_up", "subtitles_on", "stop", "activate_window",
  ]);
  expect(list.at(-2)).toEqual({ action: "stop", value: undefined });
  expect(list.at(-3)).toEqual({ action: "subtitles_on", value: false });
  expect(list.at(-1).value).toEqual({ window: "videos", parameters: ["videodb://movies/titles/"] });
});

test("the Pin tile opens Library; Resume plays with resume from the strip and the Now view", async ({ page }) => {
  await mount(page, "idle");
  const c = page.locator("kodi-card");
  await c.locator(".kk-resume").click();
  await expect.poll(() => calls(page, "kodi/play")).toHaveLength(1);
  expect((await calls(page, "kodi/play"))[0]).toMatchObject({ item: { kind: "movie", id: 11 }, mode: "now", resume: true });
  await c.locator(".kk-pin").click();
  await expect(c.locator(".kc-search-library")).toBeVisible();
  await expect(c.locator(".kk-back")).toBeVisible();
  await c.locator(".kk-back").click();
  await expect(c.locator(".kk-strip")).toBeVisible();
});

test("header Search and Library open their panes with the back arrow", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false } });
  const c = page.locator("kodi-card");
  await c.locator(".kk-head [data-btn=search]").click();
  await expect(c.locator(".kc-search-search")).toBeVisible();
  await expect(c.locator(".kc-search-input")).toBeVisible();
  expect(await fits(page, 664)).toMatchObject({ bad: [] });
  await shot(page, "one-faces-search-light");
  await c.locator(".kk-back").click();
  await c.locator(".kk-head [data-btn=library]").click();
  await expect(c.locator(".kc-search-library")).toBeVisible();
  await expect(c.locator(".kc-search-library .kc-search-content > *").first()).toBeVisible();
  await shot(page, "one-faces-library-light");
});

test("Tabs layout: four tabs; idle Now shows Continue watching, Resume and Next episodes", async ({ page }) => {
  await mount(page, "idle", { config: { layout: "tabs" } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-tabs [role=tab]")).toHaveText(["Now", "Remote", "Library", "Search"]);
  await expect(c.locator(".kk-tabs [aria-selected=true]")).toHaveText("Now");
  await expect(c.locator(".kk-head [data-btn=search]")).toHaveCount(0);
  await expect(c.locator(".kk-cont .ks-tile")).toHaveCount(3);
  await expect(c.locator(".kk-resume-btn")).toContainText("Resume Aladdin");
  await expect(c.locator(".kk-ep")).toHaveCount(3);
  await expect(c.locator(".kk-dock")).toBeHidden();
  expect(await fits(page, 664)).toMatchObject({ bad: [], noPageOverflow: true });
  await shot(page, "one-tabs-idle-light");
  await c.locator(".kk-tabs [data-tab=remote]").click();
  await expect(c.locator(".kk-keys-list button")).toHaveText(["Keyboard", "Back", "Home", "Info", "Menu"]);
  await expect(c.locator(".kk-pin")).toBeHidden();
  await expect(c.locator(".kk-p-remote .ks-short button")).toHaveCount(6);
  expect(await fits(page, 664)).toMatchObject({ bad: [] });
  await shot(page, "one-tabs-remote-light");
  // arrow keys move between tabs
  await c.locator(".kk-tabs [data-tab=remote]").focus();
  await page.keyboard.press("ArrowRight");
  await expect(c.locator(".kk-tabs [aria-selected=true]")).toHaveText("Library");
});

test("Tabs layout: the card follows playback; idle_now hide leaves three tabs; tabs option sets the order", async ({ page }) => {
  await mount(page, "playing", { config: { layout: "tabs" } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-tabs [aria-selected=true]")).toHaveText("Now");
  await expect(c.locator(".kc-now-title")).toBeVisible();
  await push(page, "idle");
  await expect(c.locator(".kk-tabs [aria-selected=true]")).toHaveText("Remote");
  await push(page, "playing");
  await expect(c.locator(".kk-tabs [aria-selected=true]")).toHaveText("Now");
  await mount(page, "idle", { config: { layout: "tabs", idle_now: "hide", tabs: ["remote", "now", "search"] } });
  await expect(page.locator("kodi-card .kk-tabs [role=tab]")).toHaveText(["Remote", "Search"]);
  expect(await fits(page, 664)).toMatchObject({ bad: [] });
});

for (const [name, size, width] of [["690", [800, 900], 690], ["1280", [1280, 800], 872]]) {
  for (const layout of ["faces", "tabs"]) {
    test(`wide card (${name} px, layout ${layout}): now and remote side by side with the dock`, async ({ page }) => {
      await mount(page, "playing", { size, width, config: { layout } });
      const c = page.locator("kodi-card");
      await expect(c.locator(".kc-now-title")).toBeVisible();
      await expect(c.locator(".ks-pad")).toBeVisible();
      await expect(c.locator(".kk-dock")).toBeVisible();
      await expect(c.locator(".kk-tabs")).toBeHidden();
      await expect(c.locator(".kk-strip")).toHaveCount(0);
      await expect(c.locator(".kk-head [data-btn=search]")).toBeVisible();
      await expect(c.locator(".kk-back")).toHaveCount(0);
      const [now, pad] = await Promise.all([c.locator(".kc-now-title").boundingBox(), c.locator(".ks-pad").boundingBox()]);
      expect(pad.x).toBeGreaterThan(now.x + now.width - 1);
      expect(await fits(page, 600)).toMatchObject({ height: 600, bad: [], noPageOverflow: true });
      expect(await noScroll(page, ".kk-p-now")).toBe(true);
      expect(await noScroll(page, ".kk-p-remote")).toBe(true);
      await shot(page, `one-wide-${name}-${layout}-playing-light`);
      // Library opens on the left with the back arrow; the remote stays usable
      await c.locator(".kk-head [data-btn=library]").click();
      await expect(c.locator(".kc-search-library")).toBeVisible();
      await expect(c.locator(".kk-back")).toBeVisible();
      await expect(c.locator(".ks-pad")).toBeVisible();
      await c.locator(".kk-p-remote [data-key=select]").click();
      expect((await controls(page)).at(-1)).toEqual({ action: "select", value: undefined });
      await shot(page, `one-wide-${name}-${layout}-library-light`);
      await c.locator(".kk-back").click();
      await expect(c.locator(".kc-now-title")).toBeVisible();
    });
  }
}

test("wide card idle: Continue watching on the left, the remote on the right", async ({ page }) => {
  await mount(page, "idle", { size: [800, 900], width: 690 });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-resume-btn")).toBeVisible();
  await expect(c.locator(".ks-pad")).toBeVisible();
  expect(await fits(page, 600)).toMatchObject({ bad: [] });
  await shot(page, "one-wide-690-idle-light");
});

test("a card that is resized across 600 px switches between narrow and wide", async ({ page }) => {
  await mount(page, "playing", { size: [800, 900], width: 580, config: { auto_switch: false } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-strip")).toBeVisible();
  await page.evaluate(() => (document.getElementById("root").style.width = "640px"));
  await expect(c.locator(".kk-strip")).toBeHidden();
  await expect(c.locator(".kc-now-title")).toBeVisible();
});

test("off with when_off collapse: only the header stays, power usable", async ({ page }) => {
  await mount(page, "off", { config: { when_off: "collapse" } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-body")).toBeHidden();
  await expect(c.locator(".kk-dock")).toBeHidden();
  await expect(c.locator(".kk-status")).toBeHidden();
  await expect(c.locator(".kk-head [data-btn=power]")).toBeVisible();
});

test("off: note row, controls dimmed, power usable", async ({ page }) => {
  await mount(page, "off");
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-off")).toContainText("not reachable");
  await expect(c.locator(".kk-head .name span")).toHaveText("Off · not reachable");
  await expect(c.locator(".kk-body")).toHaveCSS("opacity", "0.35");
  await c.locator(".kk-head [data-btn=power]").click();
  expect((await calls(page, "call_service")).at(-1)).toMatchObject({ domain: "media_player", service: "turn_on" });
  await shot(page, "one-faces-off-light");
});

test("Kodi asks for text: the prompt shows and Send sends it; the Keyboard button opens one too", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false }, keyboard: KEYBOARD });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kc-ksheet")).toBeVisible();
  await c.locator(".kc-ks-input").fill("dune");
  await c.locator("[data-ks=send]").click();
  await expect.poll(() => controls(page)).toContainEqual({ action: "send_text", value: { text: "dune", done: true } });
  await push(page, "playing", { keyboard: null });
  await expect(c.locator(".kc-ksheet")).not.toBeVisible();
  await c.locator(".kk-dock [data-btn=keyboard]").click();
  await expect(c.locator(".kc-ks-input")).toBeFocused();
  await c.locator(".kc-ks-input").fill("smb://x");
  await page.keyboard.press("Enter");
  await expect.poll(() => controls(page)).toContainEqual({ action: "send_text", value: { text: "smb://x", done: true } });
  await expect(c.locator(".kc-ksheet")).not.toBeVisible();
});

test("an action that fails raises Home Assistant's toast", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false } });
  await page.evaluate(() => {
    window.hass.callWS = async () => {
      throw { message: "No player is active" };
    };
  });
  await page.locator("kodi-card .kk-keys3 [data-btn=stop]").click();
  await expect.poll(() => page.evaluate(() => window.toasts)).toEqual(["No player is active"]);
});

test("options: poster, times and volume can be hidden; clock hides 'ends'", async ({ page }) => {
  await mount(page, "playing", { config: { show: { poster: false, times: false, volume: false, clock: false } } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kc-now-title")).toBeVisible();
  await expect(c.locator(".ks-now img")).toBeHidden();
  await expect(c.locator(".ks-prog .tm")).toBeHidden();
  await expect(c.locator(".kc-now-vol")).toBeHidden();
  await mount(page, "playing", { config: { show: { clock: false } } });
  await expect(page.locator("kodi-card .kc-now-rem")).not.toContainText("ends");
  await mount(page, "playing");
  await expect(page.locator("kodi-card .kc-now-rem")).toContainText("ends");
});

test("buttons option sets the dock; unknown names are dropped", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false, buttons: ["home", "nope", "queue", "fullscreen", "power", "audio"] } });
  const c = page.locator("kodi-card");
  await expect(c.locator(".kk-dock button")).toHaveText(["Home", "Queue", "Full screen", "Power", "Audio"]);
  await c.locator(".kk-dock [data-btn=queue]").click();
  expect((await controls(page)).at(-1)).toEqual({ action: "activate_window", value: { window: "videoplaylist" } });
});

for (const [theme, dark] of [["light", false], ["dark", true]]) {
  for (const size of [[390, 844], [360, 844]]) {
    test(`long and Arabic names do not break the layout (${theme}, ${size[0]})`, async ({ page }) => {
      await mount(page, "playing", {
        dark, size, name: "Chamber's Box with a very long name that keeps going", config: { auto_switch: false },
      });
      await page.evaluate(() => {
        window.hass.push("kodi/subscribe", {
          state: window.fixtures.kodiState("playing", { item: window.fixtures.item({ title: "قصص الأنبياء مع عنوان طويل جدا جدا جدا", subtitle: "x", source: "plugin.video.jellyfin" }) }),
        });
      });
      const c = page.locator("kodi-card");
      await expect(c.locator(".kk-strip-main b")).toContainText("قصص");
      expect(await fits(page, 664)).toMatchObject({ bad: [], noPageOverflow: true });
      await shot(page, `one-faces-remote-${theme}-${size[0]}`);
      await c.locator(".kk-strip-main").click();
      expect(await fits(page, 664)).toMatchObject({ bad: [], noPageOverflow: true });
      await shot(page, `one-faces-now-${theme}-${size[0]}`);
    });
  }
}

test("the editor offers player, name and layout and writes only what differs", async ({ page }) => {
  await page.goto("/tests/frontend/card-one.html");
  const result = await page.evaluate(async () => {
    const ed = document.createElement("kodi-card-editor");
    document.body.append(ed);
    ed.setConfig({ type: "custom:kodi-card", entity: "media_player.living_room_kodi" });
    ed.hass = { states: { "media_player.living_room_kodi": { attributes: { friendly_name: "Living room Kodi" } } }, entities: { "media_player.living_room_kodi": { platform: "kodi" } } };
    const out = [];
    ed.addEventListener("config-changed", (e) => out.push(e.detail.config));
    await new Promise((r) => setTimeout(r, 100));
    ed.shadowRoot.querySelector("[data-layout=tabs]").click();
    ed.shadowRoot.querySelector("[data-layout=faces]").click();
    return out;
  });
  expect(result).toEqual([
    { type: "custom:kodi-card", entity: "media_player.living_room_kodi", layout: "tabs" },
    { type: "custom:kodi-card", entity: "media_player.living_room_kodi" },
  ]);
});

test("the strip's Pause button pauses; leaving the Now view on stop keeps Library open", async ({ page }) => {
  await mount(page, "playing", { config: { auto_switch: false } });
  const c = page.locator("kodi-card");
  await c.locator(".kk-strip [data-btn=playpause]").click();
  expect((await controls(page)).at(-1)).toEqual({ action: "play_pause", value: undefined });
  await c.locator(".kk-head [data-btn=library]").click();
  await page.evaluate(() => window.card._config.auto_switch = true);
  await push(page, "idle");
  await expect(c.locator(".kc-search-library")).toBeVisible();
});

test("a tile resumes the item by id; setConfig while playing shows the Now view", async ({ page }) => {
  await mount(page, "idle", { config: { layout: "tabs" } });
  const c = page.locator("kodi-card");
  await c.locator(".kk-cont .ks-tile").nth(1).click();
  expect((await calls(page, "kodi/play"))[0]).toMatchObject({ item: { kind: "movie", id: 12 }, resume: true });
  await push(page, "playing");
  await page.evaluate(() => window.card.setConfig({ type: "custom:kodi-card", entity: "media_player.living_room_kodi" }));
  await expect(c.locator(".kc-now-title")).toBeVisible();
});
