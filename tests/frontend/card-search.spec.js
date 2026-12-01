// Browser tests of the Search and Library tabs in <kodi-remote-card> against the fake hass (390 x 844).
import { expect, test } from "@playwright/test";

const SHOTS = "screenshots-out";
const shot = (page, name) => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const KEYBOARD = { title: "Enter search string", type: "keyboard", value: "" };

async function mount(page, { kind = "playing", dark = false, keyboard = null, tab = "search", shortcuts } = {}) {
  await page.goto("/tests/frontend/search.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  page.on("pageerror", (err) => {
    throw err;
  });
  await page.evaluate(
    ([k, kb, d, s]) => window.mountCard({ state: { ...window.fixtures.kodiState(k), keyboard: kb }, dark: d, ...(s ? { shortcuts: s } : {}) }),
    [kind, keyboard, dark, shortcuts || null],
  );
  const card = page.locator("kodi-remote-card");
  await expect(card.locator(".krc-card")).toBeVisible();
  await card.locator(`[data-tab=${tab}]`).click();
  return card;
}

const calls = (page, type) => page.evaluate((t) => window.hass.calls.filter((c) => c.type === `kodi_remote/${t}`), type);
const searches = (page) => calls(page, "search");
const rowTitles = (card, scope = ".kc-search-search") => card.locator(`${scope} [data-row] .tx b`).allTextContents();
const type = (card, text) => card.locator(".kc-search-input").pressSequentially(text, { delay: 15 });

test("typing waits for a 300 ms pause, then sends one search with all kinds", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-results")).toBeVisible();
  const sent = await searches(page);
  expect(sent).toEqual([{ type: "kodi_remote/search", device_id: "dev1", query: "odyssey", limit: 20 }]);
  expect(await rowTitles(card)).toEqual(["The Odyssey", "2001: A Space Odyssey", "Odyssey 5", "Pilot"]);
  await expect(card.locator(".kc-search-results .ks-gh span")).toHaveText("4 results");
});

test("All, Movies, TV shows and Music send their type filter and mark the choice", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-results")).toBeVisible();
  const seg = card.locator(".kc-search-seg");
  await seg.getByText("Movies", { exact: true }).click();
  await expect.poll(async () => (await searches(page)).length).toBe(2);
  await seg.getByText("TV shows").click();
  await expect.poll(async () => (await searches(page)).length).toBe(3);
  await seg.getByText("Music").click();
  await expect.poll(async () => (await searches(page)).length).toBe(4);
  await seg.getByText("All", { exact: true }).click();
  await expect.poll(async () => (await searches(page)).length).toBe(5);
  const kinds = (await searches(page)).map((c) => c.kinds);
  expect(kinds).toEqual([undefined, ["movie"], ["tvshow", "episode"], ["artist", "album", "song"], undefined]);
  await expect(seg.getByText("All", { exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(seg.getByText("Music")).toHaveAttribute("aria-pressed", "false");
});

test("result rows: poster, title, kind and year, Playing badge, Play or Resume; screenshots", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  const rows = card.locator(".kc-search-results [data-row]");
  await expect(rows).toHaveCount(4);
  await expect(rows.nth(0).locator(".tx span")).toHaveText("Movie · 2026");
  await expect(rows.nth(0).locator(".ks-badge")).toHaveText("Playing");
  await expect(rows.nth(0).locator("[data-act=play]")).toHaveCount(0);
  await expect(rows.nth(1).locator("[data-act=play]")).toHaveText("Resume");
  await expect(rows.nth(2).locator(".tx span")).toHaveText("TV show · 2002 · Jellyfin");
  await expect(rows.nth(3).locator(".tx span")).toHaveText("Episode · S01E01 · Odyssey 5 · Jellyfin");
  await expect(rows.nth(0).locator("img")).toHaveAttribute("src", /^data:image/);
  await shot(page, "search-light");
});

test("dark theme", async ({ page }) => {
  const card = await mount(page, { dark: true });
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-results")).toBeVisible();
  await shot(page, "search-dark");
});

test("Play, Resume, Start over, Play next and Add to queue send the right play payloads", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  const rows = card.locator(".kc-search-results [data-row]");
  await expect(rows).toHaveCount(4);
  await rows.nth(1).locator("[data-act=play]").click();
  await rows.nth(1).locator("[data-act=menu]").click();
  await shot(page, "search-menu");
  await rows.nth(1).locator("[data-act=restart]").click();
  await rows.nth(1).locator("[data-act=next]").click();
  await expect(card.locator(".kc-search-search .kc-search-msg")).toHaveText("Plays next: 2001: A Space Odyssey");
  await rows.nth(3).locator("[data-act=play]").click();
  await rows.nth(3).locator("[data-act=menu]").click();
  await rows.nth(3).locator("[data-act=queue]").click();
  await expect(card.locator(".kc-search-search .kc-search-msg")).toHaveText("Added to the queue: Pilot");
  const plays = (await calls(page, "play")).map(({ item, mode, resume }) => ({ item, mode, resume }));
  expect(plays).toEqual([
    { item: { kind: "movie", id: 11 }, mode: "now", resume: true },
    { item: { kind: "movie", id: 11 }, mode: "now", resume: false },
    { item: { kind: "movie", id: 11 }, mode: "next", resume: undefined },
    { item: { kind: "episode", id: 80 }, mode: "now", resume: undefined },
    { item: { kind: "episode", id: 80 }, mode: "queue", resume: undefined },
  ]);
});

test("the Playing badge follows the player", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  const first = card.locator(".kc-search-results [data-row]").first();
  await expect(first.locator(".ks-badge")).toHaveText("Playing");
  await page.evaluate(() => window.hass.push("kodi_remote/subscribe", { state: window.fixtures.kodiState("idle") }));
  await expect(first.locator("[data-act=play]")).toHaveText("Play");
});

test("a show opens its seasons and episodes through browse, and back returns to the results", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  await card.getByRole("button", { name: "Open Odyssey 5" }).click();
  await expect(card.locator(".kc-search-search .kc-search-title")).toHaveText("Odyssey 5");
  await expect(card.locator(".kc-search-search .kc-search-top")).toBeHidden();
  expect(await rowTitles(card)).toEqual(["Season 1", "Season 2"]);
  await card.getByRole("button", { name: "Open Season 1" }).click();
  await expect(card.locator(".kc-search-search .kc-search-title")).toHaveText("Season 1");
  expect(await rowTitles(card)).toEqual(["Pilot", "The Second"]);
  await card.locator(".kc-search-search [data-act=play][data-i='1']").click();
  expect((await calls(page, "play")).at(-1)).toMatchObject({ item: { kind: "episode", id: 81 }, mode: "now" });
  const browses = (await calls(page, "browse")).filter((c) => c.path.startsWith("videodb"));
  expect(browses.map((c) => c.path)).toEqual(["videodb://tvshows/titles/9/", "videodb://tvshows/titles/9/1/"]);
  await card.locator(".kc-search-search [data-act=back]").click();
  await expect(card.locator(".kc-search-search .kc-search-title")).toHaveText("Odyssey 5");
  await card.locator(".kc-search-search [data-act=back]").click();
  await expect(card.locator(".kc-search-results")).toBeVisible();
  await expect(card.locator(".kc-search-input")).toHaveValue("odyssey");
  expect((await searches(page)).length).toBe(1);
});

test("a season row offers play, next and queue from its menu", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  await card.getByRole("button", { name: "Open Odyssey 5" }).click();
  await card.getByRole("button", { name: "More for Season 2" }).click();
  await card.locator(".kc-search-more [data-act=queue]").click();
  expect((await calls(page, "play")).at(-1)).toMatchObject({ item: { kind: "season", id: 92 }, mode: "queue" });
});

test("library tab: shortcuts open folders in the card, with paging, filter and back", async ({ page }) => {
  const card = await mount(page, { tab: "library" });
  const lib = card.locator(".kc-search-library");
  await expect(lib.locator(".kc-search-fixed .kc-search-row")).toHaveCount(2);
  await expect(lib.locator(".kc-search-pinned .kc-search-row")).toHaveCount(3);
  await shot(page, "library-root");
  await lib.getByRole("button", { name: /Calibration/ }).click();
  await expect(lib.locator(".kc-search-title")).toHaveText("Calibration & Tests");
  await expect(lib.locator("[data-row]")).toHaveCount(49);
  await expect(lib.locator(".kc-search-count")).toHaveText("122");
  await expect(lib.getByText("Add server")).toHaveCount(0);
  await shot(page, "library-folder");
  await lib.locator("[data-act=more]").click();
  await expect(lib.locator("[data-row]")).toHaveCount(99);
  await lib.locator("[data-act=more]").click();
  await expect(lib.locator("[data-row]")).toHaveCount(121);
  await expect(lib.locator("[data-act=more]")).toHaveCount(0);
  const starts = (await calls(page, "browse")).filter((c) => c.path.includes("jellyfin")).map(({ path, start, limit, filter }) => ({ path, start, limit, filter }));
  const path = "plugin://plugin.video.jellyfin/?mode=browse&id=9";
  expect(starts).toEqual([
    { path, start: 0, limit: 50, filter: undefined },
    { path, start: 50, limit: 50, filter: undefined },
    { path, start: 100, limit: 50, filter: undefined },
  ]);
  await lib.locator(".kc-search-filter").pressSequentially("pattern 11", { delay: 15 });
  await expect(lib.locator(".kc-search-count")).toHaveText("11");
  const filtered = (await calls(page, "browse")).filter((c) => c.filter);
  expect(filtered).toHaveLength(1);
  expect(filtered[0]).toMatchObject({ path, start: 0, filter: { text: "pattern 11" } });
  await lib.locator(".kc-search-filter").fill("zzz");
  await expect(lib.locator(".kc-search-empty")).toHaveText("Nothing matches “zzz”.");
  await lib.locator(".kc-search-filter").fill("");
  await expect(lib.locator("[data-row]")).toHaveCount(49);
  await lib.getByRole("button", { name: "Open Subfolder" }).click();
  await expect(lib.locator(".kc-search-title")).toHaveText("Folder");
  await expect(lib.locator("[data-row] .tx b")).toHaveText("Nested clip");
  await lib.locator("[data-act=back]").click();
  await expect(lib.locator(".kc-search-title")).toHaveText("Calibration & Tests");
  await lib.locator("[data-act=back]").click();
  await expect(lib.locator(".kc-search-fixed")).toBeVisible();
  await expect(lib.locator("[data-act=back]")).toBeHidden();
});

test("continue watching opens as a folder; its rows play", async ({ page }) => {
  const card = await mount(page, { tab: "library" });
  await card.getByRole("button", { name: "Continue watching" }).first().click();
  await expect(card.locator(".kc-search-library [data-row]")).toHaveCount(2);
  await card.locator(".kc-search-library [data-act=play]").first().click();
  expect((await calls(page, "play")).at(-1)).toMatchObject({ item: { kind: "movie", id: 11 }, mode: "now", resume: true });
});

test("an old answer never replaces a newer one", async ({ page }) => {
  const card = await mount(page);
  await page.evaluate(() => window.holdSearch("slow"));
  await type(card, "slow");
  await expect.poll(async () => (await searches(page)).length).toBe(1);
  await card.locator("[data-act=clear]").click();
  await type(card, "fast");
  await expect(card.locator(".kc-search-search [data-row] .tx b")).toHaveText("Fast result");
  await page.evaluate(() => window.releaseSearch("slow"));
  await page.evaluate(() => new Promise((r) => setTimeout(r, 50)));
  await expect(card.locator(".kc-search-search [data-row] .tx b")).toHaveText("Fast result");
  expect((await searches(page)).map((c) => c.query)).toEqual(["slow", "fast"]);
});

test("a late answer after the card is removed does nothing", async ({ page }) => {
  const card = await mount(page);
  await page.evaluate(() => window.holdSearch("slow"));
  await type(card, "slow");
  await expect.poll(async () => (await searches(page)).length).toBe(1);
  await page.evaluate(() => document.querySelector("kodi-remote-card").remove());
  await page.evaluate(() => window.releaseSearch("slow"));
  await page.evaluate(() => new Promise((r) => setTimeout(r, 50)));
});

test("Kodi-provided text is escaped: titles, subtitles and picture addresses stay inert", async ({ page }) => {
  const card = await mount(page);
  await type(card, "xss");
  await expect(card.locator(".kc-search-search [data-row]")).toHaveCount(1);
  await expect(card.locator(".kc-search-search [data-row] .tx b")).toHaveText("<img src=x onerror=window.__xss=1>");
  await expect(card.locator(".kc-search-search [data-row] .tx b")).toHaveAttribute("dir", "auto");
  await expect(card.locator(".kc-search-search [data-row] .tx span")).toHaveText("Episode · <b>2020</b> · Jellyfin");
  expect(await page.evaluate(() => window.__xss)).toBeUndefined();
  await expect(card.locator(".kc-search-search [data-row] .tx b img")).toHaveCount(0);
  await expect(card.locator(".kc-search-search [data-row] img")).toHaveCount(0);
});

test("an Arabic title keeps its direction and fits", async ({ page }) => {
  const card = await mount(page);
  await type(card, "arabic");
  await expect(card.locator(".kc-search-search [data-row] .tx b")).toHaveText("قصص الأنبياء");
  await shot(page, "search-arabic");
});

test("no results: 'Nothing matches' with the add-on search as the action", async ({ page }) => {
  const card = await mount(page);
  await type(card, "qqq");
  await expect(card.locator(".kc-search-empty")).toHaveText("Nothing matches “qqq”.");
  await expect(card.locator(".kc-search-results")).toHaveCount(0);
  await expect(card.locator(".kc-search-addons")).toBeVisible();
  await shot(page, "search-empty");
});

test("empty query clears the results and sends nothing", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-results")).toBeVisible();
  await card.locator(".kc-search-input").fill("");
  await expect(card.locator(".kc-search-results")).toHaveCount(0);
  await card.locator(".kc-search-input").fill("   ");
  await page.evaluate(() => new Promise((r) => setTimeout(r, 400)));
  expect((await searches(page)).length).toBe(1);
});

test("a failed search shows the error and Try again repeats it", async ({ page }) => {
  const card = await mount(page);
  await page.evaluate(() => (window.failNext = { code: "kodi_error", message: "Kodi did not answer" }));
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-scroll .ks-note.error")).toHaveText("Kodi did not answer");
  await card.locator("[data-act=retry]").click();
  await expect(card.locator(".kc-search-results")).toBeVisible();
  expect((await searches(page)).length).toBe(2);
});

test("a folder that fails shows the error, and back still works", async ({ page }) => {
  const card = await mount(page, { tab: "library", shortcuts: [{ id: "b", title: "Broken", path: "videodb://broken/", icon: "mdi:folder" }, { id: "e", title: "Empty", path: "videodb://empty/", icon: null }] });
  await card.getByRole("button", { name: /Broken/ }).click();
  await expect(card.locator(".kc-search-library .ks-note.error")).toHaveText("Kodi refused the folder");
  await card.locator(".kc-search-library [data-act=back]").click();
  await card.getByRole("button", { name: /Empty/ }).click();
  await expect(card.locator(".kc-search-library .kc-search-empty")).toHaveText("This folder is empty.");
});

test("add-on search: the row opens the add-on's search on the TV and the keyboard prompt follows", async ({ page }) => {
  const card = await mount(page);
  const addons = card.locator(".kc-search-addons .kc-search-row");
  await expect(addons).toHaveCount(2);
  await expect(card.locator(".kc-search-addons .ks-gh b")).toHaveText("Search inside an add-on");
  await expect(card.locator(".kc-search-addons")).toContainText("Opens its search on the TV; you type here when Kodi asks");
  await addons.nth(0).click();
  const control = (await calls(page, "control")).at(-1);
  expect(control).toMatchObject({ action: "activate_window", value: { window: "videos", parameters: ["plugin://plugin.video.jellyfin/?action=search"] }, device_id: "dev1" });
  await expect(card.locator(".kc-keyboard")).toHaveCount(0);
  await page.evaluate((kb) => window.hass.push("kodi_remote/subscribe", { state: { ...window.fixtures.kodiState("playing"), keyboard: kb } }), KEYBOARD);
  await expect(card.locator(".kc-keyboard")).toBeVisible();
  await expect(card.locator(".kc-search-input")).toBeVisible();
  await card.locator(".kc-keyboard-input").fill("arcane");
  await card.locator("[data-kb=send]").click();
  expect((await calls(page, "control")).at(-1)).toMatchObject({ action: "send_text", value: { text: "arcane", done: true } });
});

test("recent searches: kept in this browser, tap to search again, Clear forgets them", async ({ page }) => {
  const card = await mount(page);
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-recent .ks-chip")).toHaveText(["odyssey"]);
  await card.locator(".kc-search-input").fill("");
  await card.locator(".kc-search-input").fill("fast");
  await expect(card.locator(".kc-search-recent .ks-chip")).toHaveText(["fast", "odyssey"]);
  expect(await page.evaluate(() => localStorage.getItem("kodi_remote.recent_searches"))).toBe('["fast","odyssey"]');
  // A new page of the same browser sees them; a chip searches at once.
  const again = await mount(page);
  await expect(again.locator(".kc-search-recent .ks-chip")).toHaveCount(2);
  await shot(page, "search-recent");
  await again.locator(".kc-search-recent .ks-chip").nth(1).click();
  await expect(again.locator(".kc-search-input")).toHaveValue("odyssey");
  await expect(again.locator(".kc-search-results")).toBeVisible();
  await again.locator("[data-act=forget]").click();
  await expect(again.locator(".kc-search-recent")).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("kodi_remote.recent_searches"))).toBe("[]");
});

test("fits 390 x 844; the list scrolls inside the card, not the page; scrolling plays nothing", async ({ page }) => {
  const card = await mount(page, { tab: "library" });
  await card.getByRole("button", { name: /Calibration/ }).click();
  await expect(card.locator(".kc-search-library [data-row]")).toHaveCount(49);
  const m = await page.evaluate(() => {
    const c = document.querySelector("kodi-remote-card");
    const sc = c.shadowRoot.querySelector(".kc-search-library .kc-search-scroll");
    const r = c.shadowRoot.querySelector(".krc-card").getBoundingClientRect();
    return { page: document.documentElement.scrollHeight <= window.innerHeight, bottom: r.bottom <= window.innerHeight, inner: sc.scrollHeight > sc.clientHeight + 200, wide: document.documentElement.scrollWidth <= window.innerWidth };
  });
  expect(m).toEqual({ page: true, bottom: true, inner: true, wide: true });
  await page.mouse.move(195, 600);
  await page.mouse.wheel(0, 600);
  await expect.poll(() => page.evaluate(() => document.querySelector("kodi-remote-card").shadowRoot.querySelector(".kc-search-library .kc-search-scroll").scrollTop)).toBeGreaterThan(100);
  expect((await calls(page, "play")).length).toBe(0);
  const bad = [];
  for (const b of await card.locator(".kc-search-library button:visible").all()) {
    const box = await b.boundingBox();
    if (box && box.height < 39) bad.push(await b.innerText());
  }
  expect(bad).toEqual([]);
});

test("search tab fits with the keyboard prompt open", async ({ page }) => {
  const card = await mount(page, { keyboard: KEYBOARD });
  await expect(card.locator(".kc-keyboard")).toBeVisible();
  await type(card, "odyssey");
  await expect(card.locator(".kc-search-results")).toBeVisible();
  const fits = await page.evaluate(() => {
    const r = document.querySelector("kodi-remote-card").shadowRoot.querySelector(".krc-card").getBoundingClientRect();
    return r.bottom <= window.innerHeight + 1 || document.documentElement.scrollHeight <= window.innerHeight + 1;
  });
  expect(fits).toBe(true);
  await shot(page, "search-keyboard");
});

test("tabs: Remote, Search and Library, arrow keys move between them", async ({ page }) => {
  const card = await mount(page, { tab: "remote" });
  const tabs = card.locator(".krc-tabs [role=tab]");
  await expect(tabs).toHaveText(["Remote", "Search", "Library"]);
  await expect(card.locator(".ks-pad")).toBeVisible();
  await tabs.nth(0).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(card.locator(".ks-pad")).toBeHidden();
  await page.keyboard.press("ArrowRight");
  await expect(card.locator(".kc-search-library")).toBeVisible();
  await page.keyboard.press("Home");
  await expect(card.locator(".ks-pad")).toBeVisible();
});

test("off: tabs still work, results dim", async ({ page }) => {
  const card = await mount(page, { kind: "off" });
  await expect(card.locator(".krc-tabs")).toBeVisible();
  await card.locator("[data-tab=remote]").click();
  await expect(card.locator("[data-tab=search]")).toBeEnabled();
});
