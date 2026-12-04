// Browser tests of <kodi-card-editor> (card settings) against the fake hass. Screenshots go to screenshots-out/.
import { expect, test } from "@playwright/test";

const SHOTS = "screenshots-out";

async function mount(page, opts = {}) {
  await page.goto("/tests/frontend/card-editor.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate((o) => window.mountEditor(o), opts);
  await expect(page.locator("kodi-card-editor .kk-ed")).toBeVisible();
}

const ed = (page) => page.locator("kodi-card-editor");
const last = (page) => page.evaluate(() => window.configs.at(-1));
const count = (page) => page.evaluate(() => window.configs.length);
const calls = (page, type) => page.evaluate((t) => window.hass.calls.filter((c) => c.type === t), type);
const order = (page, list) => ed(page).locator(`[data-list=${list}] > li`).evaluateAll((els) => els.map((e) => e.dataset.id));
const ENTITY = "media_player.living_room_kodi";
const BASE = { type: "custom:kodi-card", entity: ENTITY };

for (const dark of [false, true]) {
  test(`full editor renders and fits 390 wide (${dark ? "dark" : "light"})`, async ({ page }) => {
    await mount(page, { dark });
    await expect(ed(page).getByRole("heading", { name: "Show" })).toBeVisible();
    await expect(ed(page).locator("[data-list=pins] > li")).toHaveCount(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    // touch targets are at least 44 px
    const small = await ed(page).locator("button:visible").evaluateAll((els) =>
      els.filter((e) => e.getBoundingClientRect().height < 43).map((e) => e.textContent.trim() || e.dataset.fk),
    );
    expect(small).toEqual([]);
    await page.screenshot({ path: `${SHOTS}/editor-faces-${dark ? "dark" : "light"}.png`, fullPage: true });
  });
}

test("the editor survives hass arriving before the config", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mount(page, { hassFirst: true });
  await expect(ed(page).getByRole("heading", { name: "Show" })).toBeVisible();
  expect(await order(page, "buttons")).not.toEqual([]);
  expect(errors).toEqual([]);
});

test("when the box is off: dim is the default and collapse is written", async ({ page }) => {
  await mount(page);
  await ed(page).locator("[data-off=collapse]").click();
  expect((await last(page)).when_off).toBe("collapse");
  await ed(page).locator("[data-off=dim]").click();
  expect((await last(page)).when_off).toBeUndefined();
});

test("a fresh editor writes nothing; default values are not written", async ({ page }) => {
  await mount(page);
  expect(await count(page)).toBe(0);
  // a chip off then on again returns to the default, so show disappears from the YAML
  await ed(page).locator("[data-show=volume]").click();
  expect((await last(page)).show).toEqual({ volume: false });
  await ed(page).locator("[data-show=volume]").click();
  expect(await last(page)).toEqual(BASE);
  await ed(page).locator("[data-layout=tabs]").click();
  expect((await last(page)).layout).toBe("tabs");
  await ed(page).locator("[data-layout=faces]").click();
  expect(await last(page)).toEqual(BASE);
});

test("name, show chips, layout and auto switch write the right YAML", async ({ page }) => {
  await mount(page);
  await ed(page).locator(".kk-ed-name").fill("Den");
  await ed(page).locator(".kk-ed-name").press("Tab");
  expect((await last(page)).name).toBe("Den");
  await ed(page).locator(".kk-ed-name").fill("");
  await ed(page).locator(".kk-ed-name").press("Tab");
  expect(await last(page)).toEqual(BASE);
  for (const id of ["poster", "times", "clock"]) await ed(page).locator(`[data-show=${id}]`).click();
  expect((await last(page)).show).toEqual({ poster: false, times: false, clock: false });
  await expect(ed(page).locator("[data-show=poster]")).toHaveAttribute("aria-pressed", "false");
  // both switches are one setting
  await ed(page).locator("[data-auto]").first().click();
  expect((await last(page)).auto_switch).toBe(false);
  await expect(ed(page).locator("[data-auto]").nth(1)).toHaveAttribute("aria-checked", "false");
  await ed(page).locator("[data-auto]").nth(1).click();
  expect("auto_switch" in (await last(page))).toBe(false);
});

test("Tabs: idle_now and the tabs list write only what differs", async ({ page }) => {
  await mount(page, { config: { ...BASE, layout: "tabs" } });
  await expect(ed(page).locator("[data-auto]")).toHaveCount(0);
  expect(await order(page, "tabs")).toEqual(["now", "remote", "library", "search"]);
  await ed(page).locator("[data-idle=hide]").click();
  expect((await last(page)).idle_now).toBe("hide");
  await ed(page).locator("[data-idle=show]").click();
  expect("idle_now" in (await last(page))).toBe(false);
  await ed(page).locator("[data-list=tabs] [data-eye=library]").click();
  expect((await last(page)).tabs).toEqual(["now", "remote", "search"]);
  await ed(page).locator("[data-list=tabs] [data-eye=library]").click();
  expect("tabs" in (await last(page))).toBe(false);
  await page.screenshot({ path: `${SHOTS}/editor-tabs.png`, fullPage: true });
});

test("buttons reorder with the keyboard, announce, drop and cancel", async ({ page }) => {
  await mount(page);
  expect(await order(page, "buttons")).toEqual(["keyboard", "back", "home", "info", "menu"]);
  const handle = (id) => ed(page).locator(`[data-list=buttons] [data-fk="h-buttons-${id}"]`);
  await handle("keyboard").focus();
  await page.keyboard.press("Space");
  await expect(ed(page).locator(".kk-ed-live")).toContainText("picked up");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(ed(page).locator(".kk-ed-live")).toContainText("position 3 of 5");
  expect(await count(page)).toBe(0); // nothing written before the drop
  await page.keyboard.press("Enter");
  expect(await order(page, "buttons")).toEqual(["back", "home", "keyboard", "info", "menu"]);
  expect((await last(page)).buttons).toEqual(["back", "home", "keyboard", "info", "menu"]);
  await expect(handle("keyboard")).toBeFocused();
  // Escape cancels
  await page.keyboard.press("Space");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Escape");
  expect(await order(page, "buttons")).toEqual(["back", "home", "keyboard", "info", "menu"]);
  expect((await last(page)).buttons).toEqual(["back", "home", "keyboard", "info", "menu"]);
  expect(await count(page)).toBe(1);
  // moving back to the default order drops the key from the YAML
  await handle("keyboard").focus();
  await page.keyboard.press("Space");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Space");
  expect("buttons" in (await last(page))).toBe(false);
});

test("buttons reorder by pointer drag", async ({ page }) => {
  await mount(page);
  const h = ed(page).locator(`[data-list=buttons] [data-fk="h-buttons-keyboard"]`);
  const target = ed(page).locator(`[data-list=buttons] > li[data-id=info]`);
  const a = await h.boundingBox();
  const t = await target.boundingBox();
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(a.x + a.width / 2, a.y + 20, { steps: 3 });
  await page.mouse.move(a.x + a.width / 2, t.y + t.height * 1.3, { steps: 20 });
  await page.mouse.up();
  expect(await order(page, "buttons")).toEqual(["back", "home", "info", "keyboard", "menu"]);
  expect((await last(page)).buttons).toEqual(["back", "home", "info", "keyboard", "menu"]);
});

test("eye hides and shows a button, More buttons adds one, YAML follows", async ({ page }) => {
  await mount(page);
  await ed(page).locator("[data-list=buttons] [data-eye=home]").click();
  expect((await last(page)).buttons).toEqual(["keyboard", "back", "info", "menu"]);
  // the hidden row stays in the list (dimmed) and the eye brings it back in place
  await expect(ed(page).locator("[data-list=buttons] > li[data-id=home]")).toHaveClass(/is-off/);
  await ed(page).locator("[data-list=buttons] [data-eye=home]").click();
  expect("buttons" in (await last(page))).toBe(false);
  // More buttons
  await expect(ed(page).locator("[data-more]")).toHaveCount(7);
  await ed(page).locator("[data-more=stop]").click();
  expect((await last(page)).buttons).toEqual(["keyboard", "back", "home", "info", "menu", "stop"]);
  expect(await order(page, "buttons")).toContain("stop");
  await expect(ed(page).locator("[data-more=stop]")).toHaveCount(0);
  // the last visible one cannot be hidden
  for (const id of ["keyboard", "back", "home", "info", "menu"]) await ed(page).locator(`[data-list=buttons] [data-eye=${id}]`).click();
  await expect(ed(page).locator("[data-list=buttons] [data-eye=stop]")).toBeDisabled();
  expect((await last(page)).buttons).toEqual(["stop"]);
  await page.screenshot({ path: `${SHOTS}/editor-buttons.png`, fullPage: true });
});

test("a config set by the card (setConfig round trip) keeps hidden rows", async ({ page }) => {
  await mount(page);
  await ed(page).locator("[data-list=buttons] [data-eye=home]").click();
  await page.evaluate(() => window.editor.setConfig(window.configs.at(-1)));
  await expect(ed(page).locator("[data-list=buttons] > li[data-id=home]")).toHaveClass(/is-off/);
});

test("pins: unpin and reorder save with kodi/home/set and the revision; the YAML is untouched", async ({ page }) => {
  await mount(page);
  await ed(page).locator("[data-unpin=tv]").click();
  await expect(ed(page).locator("[data-list=pins] > li")).toHaveCount(2);
  let sets = await calls(page, "kodi/home/set");
  expect(sets).toHaveLength(1);
  expect(sets[0].revision).toBe(3);
  expect(sets[0].layout.shortcuts.map((s) => s.id)).toEqual(["movies", "music"]);
  expect(sets[0].device_id).toBe("dev1");
  // reorder by keyboard: Music above Movies
  await ed(page).locator('[data-fk="h-pins-music"]').focus();
  await page.keyboard.press("Space");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Space");
  await expect.poll(async () => (await calls(page, "kodi/home/set")).length).toBe(2);
  sets = await calls(page, "kodi/home/set");
  expect(sets[1].revision).toBe(4);
  expect(sets[1].layout.shortcuts.map((s) => s.id)).toEqual(["music", "movies"]);
  expect(await order(page, "pins")).toEqual(["music", "movies"]);
  expect(await count(page)).toBe(0); // pins never touch the card YAML
});

test("pins: pin a folder by browsing Kodi", async ({ page }) => {
  await mount(page);
  await ed(page).locator("[data-browse-open]").click();
  await expect(ed(page).locator("[data-browse-pin]")).toBeDisabled(); // not the root
  await ed(page).locator("[data-browse-in]", { hasText: "Videos" }).click();
  await expect(ed(page).locator(".kk-ed-browse b")).toHaveText("Videos");
  await page.screenshot({ path: `${SHOTS}/editor-browse.png`, fullPage: true });
  await ed(page).locator("[data-browse-in]", { hasText: "Calibration" }).click();
  await expect(ed(page).locator(".kk-ed-browse b")).toContainText("plugin://");
  await ed(page).locator("[data-browse-back]").click();
  await ed(page).locator("[data-browse-in]", { hasText: "Calibration" }).click();
  await ed(page).locator("[data-browse-pin]").click();
  await expect(ed(page).locator("[data-list=pins] > li")).toHaveCount(4);
  const browses = await calls(page, "kodi/browse");
  expect(browses[0].path).toBeNull();
  expect(browses[1].path).toBe("library://video/");
  const sets = await calls(page, "kodi/home/set");
  expect(sets).toHaveLength(1);
  const added = sets[0].layout.shortcuts.at(-1);
  expect(added).toMatchObject({ title: expect.any(String), path: "plugin://plugin.video.jellyfin/?id=9", icon: "mdi:folder" });
  expect(added.id).toMatch(/^[a-z0-9_-]{1,64}$/);
  await expect(ed(page).locator("[data-browse-pin]")).toContainText("Pinned");
  await ed(page).locator("[data-browse-close]").click();
  await expect(ed(page).locator("[data-browse-open]")).toBeVisible();
  expect(await count(page)).toBe(0);
});

test("pins: a revision conflict reloads the layout and retries once", async ({ page }) => {
  await mount(page);
  // someone else pinned a folder and bumped the revision after the editor loaded
  await page.evaluate(() => {
    window.homeState.revision = 7;
    window.homeState.layout.shortcuts.push({ id: "other", title: "Other", path: "videodb://other/", icon: "mdi:folder" });
  });
  await ed(page).locator("[data-unpin=tv]").click();
  await expect(ed(page).locator("[data-list=pins] > li")).toHaveCount(3);
  expect(await order(page, "pins")).toEqual(["movies", "music", "other"]);
  const sets = await calls(page, "kodi/home/set");
  expect(sets.map((s) => s.revision)).toEqual([3, 7]);
  expect(await calls(page, "kodi/home/get")).toHaveLength(2);
  expect(await page.evaluate(() => window.homeState.revision)).toBe(8);
});

test("pins: a second conflict is shown, not retried forever", async ({ page }) => {
  await mount(page, { failSet: true });
  await ed(page).locator("[data-unpin=tv]").click();
  await expect(ed(page).locator("[role=alert]")).toContainText("changed somewhere else");
  expect(await calls(page, "kodi/home/set")).toHaveLength(2);
});

test("every control is reachable with Tab and shows a focus ring", async ({ page }) => {
  await mount(page);
  await ed(page).locator(".kk-ed-entity").focus();
  const seen = new Set();
  for (let i = 0; i < 60; i++) {
    await page.keyboard.press("Tab");
    const info = await page.evaluate(() => {
      const el = document.querySelector("kodi-card-editor").shadowRoot.activeElement;
      return el ? { k: el.dataset.fk || el.className, ring: el.matches(":focus-visible") && getComputedStyle(el).outlineStyle !== "none" } : null;
    });
    if (!info) break;
    if (info.k.startsWith?.("h-") || info.k.startsWith?.("s-") || info.k === "pin-open") expect(info.ring).toBe(true);
    seen.add(info.k);
  }
  for (const k of ["s-poster", "l-faces", "a-1", "h-buttons-keyboard", "e-buttons-keyboard", "m-stop", "h-pins-movies", "u-movies", "pin-open"]) expect(seen).toContain(k);
});
