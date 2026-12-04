// Browser tests of the Kodi card's keyboard sheet and of pinning a folder from Library (fake hass, 390 x 844).
import { expect, test } from "@playwright/test";

const SHOTS = "screenshots-out";
const shot = (page, name) => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const KEYBOARD = { title: "Enter search string", type: "keyboard", value: "" };
const errors = [];

async function mount(page, { config = {}, keyboard = null, width = 0, dark = false, setup = "" } = {}) {
  await page.goto("/tests/frontend/card-one.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  page.on("pageerror", (err) => errors.push(err.message));
  await page.evaluate(
    async ([c, kb, w, d, code]) => {
      // `code` builds `handlers` (functions cannot cross from the test to the page).
      const handlers = code ? new Function("return (" + code + ")")()() : {};
      await window.mountCard({ state: { ...window.fixtures.kodiState("idle"), keyboard: kb }, config: c, width: w, dark: d, handlers });
    },
    [config, keyboard, width, dark, setup],
  );
  await expect(page.locator("kodi-card .kk-card")).toBeVisible();
  return page.locator("kodi-card");
}

const push = (page, extra) => page.evaluate((e) => window.hass.push("kodi_remote/subscribe", { state: { ...window.fixtures.kodiState("idle"), ...e } }), extra);
const controls = (page) =>
  page.evaluate(() => window.hass.calls.filter((c) => c.type === "kodi_remote/control").map(({ action, value }) => ({ action, value })));
const sends = async (page) => (await controls(page)).filter((c) => c.action === "send_text");

test.beforeEach(() => {
  errors.length = 0;
});
test.afterEach(() => {
  expect(errors).toEqual([]);
});

test("Kodi asks: the sheet opens by itself, Live sends the whole text after a 250 ms pause, Send finishes and it stays closed", async ({ page }) => {
  const c = await mount(page, { keyboard: KEYBOARD });
  const sheet = c.locator("dialog.kc-ksheet");
  await expect(sheet).toBeVisible();
  await expect(sheet.locator("#kc-ks-title")).toHaveText("Kodi asks for text");
  await expect(sheet.locator(".kc-ks-hint")).toHaveText("Enter search string");
  await expect(sheet.locator("[data-ks=live]")).toHaveAttribute("aria-checked", "true");
  await shot(page, "keyboard-sheet-asked-light");
  await sheet.locator(".kc-ks-input").pressSequentially("arc", { delay: 40 });
  await expect.poll(() => sends(page)).toEqual([{ action: "send_text", value: { text: "arc", done: false } }]);
  await sheet.locator(".kc-ks-input").pressSequentially("ane", { delay: 40 });
  await expect.poll(async () => (await sends(page)).at(-1)).toEqual({ action: "send_text", value: { text: "arcane", done: false } });
  await sheet.locator("[data-ks=send]").click();
  await expect.poll(async () => (await sends(page)).at(-1)).toEqual({ action: "send_text", value: { text: "arcane", done: true } });
  await expect(sheet).not.toBeVisible();
  // Kodi still reports its keyboard for a poll or two: the sheet does not come back for the same prompt.
  await push(page, { keyboard: KEYBOARD });
  await expect(sheet).not.toBeVisible();
  // A new prompt after Kodi closed the first one opens again.
  await push(page, { keyboard: null });
  await push(page, { keyboard: KEYBOARD });
  await expect(sheet).toBeVisible();
});

test("Live off sends nothing until Send; the choice is kept for the next prompt", async ({ page }) => {
  const c = await mount(page, { keyboard: KEYBOARD });
  const sheet = c.locator("dialog.kc-ksheet");
  await sheet.locator("[data-ks=live]").click();
  await expect(sheet.locator("[data-ks=live]")).toHaveAttribute("aria-checked", "false");
  await sheet.locator(".kc-ks-input").fill("dune");
  await page.waitForTimeout(500);
  expect(await sends(page)).toEqual([]);
  await sheet.locator(".kc-ks-input").press("Enter");
  await expect.poll(() => sends(page)).toEqual([{ action: "send_text", value: { text: "dune", done: true } }]);
  await push(page, { keyboard: null });
  await push(page, { keyboard: { ...KEYBOARD, title: "Again" } });
  await expect(sheet.locator("[data-ks=live]")).toHaveAttribute("aria-checked", "false");
});

test("Cancel sends Back when Kodi asked; Escape does the same; Kodi closing its keyboard closes the sheet without Back", async ({ page }) => {
  const c = await mount(page, { keyboard: KEYBOARD });
  const sheet = c.locator("dialog.kc-ksheet");
  await sheet.locator("[data-ks=cancel]").click();
  await expect(sheet).not.toBeVisible();
  expect(await controls(page)).toEqual([{ action: "back", value: undefined }]);
  await push(page, { keyboard: null });
  await push(page, { keyboard: { ...KEYBOARD, title: "Second" } });
  await expect(sheet).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(sheet).not.toBeVisible();
  expect((await controls(page)).filter((x) => x.action === "back")).toHaveLength(2);
  await push(page, { keyboard: null });
  await push(page, { keyboard: { ...KEYBOARD, title: "Third" } });
  await expect(sheet).toBeVisible();
  await push(page, { keyboard: null });
  await expect(sheet).not.toBeVisible();
  expect((await controls(page)).filter((x) => x.action === "back")).toHaveLength(2);
});

test("the Keyboard button opens 'Type on the TV'; Cancel there sends no Back; Send sends done", async ({ page }) => {
  const c = await mount(page);
  const sheet = c.locator("dialog.kc-ksheet");
  await expect(sheet).not.toBeVisible();
  await c.locator(".kk-dock [data-btn=keyboard]").click();
  await expect(sheet.locator("#kc-ks-title")).toHaveText("Type on the TV");
  await expect(sheet.locator(".kc-ks-hint")).toHaveText("Goes to the text field selected on the TV");
  await expect(sheet.locator(".kc-ks-input")).toBeFocused();
  await sheet.locator("[data-ks=cancel]").click();
  await expect(sheet).not.toBeVisible();
  expect(await controls(page)).toEqual([]);
  await c.locator(".kk-dock [data-btn=keyboard]").click();
  await sheet.locator(".kc-ks-input").fill("smb://nas/films");
  await sheet.locator("[data-ks=send]").click();
  await expect.poll(async () => (await sends(page)).at(-1)).toEqual({ action: "send_text", value: { text: "smb://nas/films", done: true } });
  await expect(sheet).not.toBeVisible();
});

test("password prompts: a password field, no Live", async ({ page }) => {
  const c = await mount(page, { keyboard: { title: "Password", type: "password", value: "secret" } });
  const sheet = c.locator("dialog.kc-ksheet");
  await expect(sheet.locator(".kc-ks-input")).toHaveAttribute("type", "password");
  await expect(sheet.locator(".kc-ks-input")).toHaveValue("");
  await expect(sheet.locator("[data-ks=live]")).toBeHidden();
  await sheet.locator(".kc-ks-input").fill("pw");
  await page.waitForTimeout(500);
  expect(await sends(page)).toEqual([]);
  await sheet.locator("[data-ks=send]").click();
  await expect.poll(() => sends(page)).toEqual([{ action: "send_text", value: { text: "pw", done: true } }]);
});

test("Paste inserts the clipboard where the browser allows it, else points to the field's own paste", async ({ page }) => {
  const c = await mount(page);
  await c.locator(".kk-dock [data-btn=keyboard]").click();
  const sheet = c.locator("dialog.kc-ksheet");
  await sheet.locator("[data-ks=live]").click();
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { value: { readText: async () => "smb://user@host/share" }, configurable: true }));
  await sheet.locator("[data-ks=paste]").click();
  await expect(sheet.locator(".kc-ks-input")).toHaveValue("smb://user@host/share");
  await sheet.locator(".kc-ks-input").fill("");
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { value: { readText: async () => { throw new Error("denied"); } }, configurable: true }));
  await sheet.locator("[data-ks=paste]").click();
  await expect(sheet.locator(".kc-ks-msg")).toHaveText("Press and hold in the field, then choose Paste.");
  await expect(sheet.locator(".kc-ks-input")).toBeFocused();
});

test("the sheet fits a phone and a wide card, light and dark; focus stays inside until it closes", async ({ page }) => {
  const c = await mount(page, { keyboard: KEYBOARD, dark: true, width: 690 });
  const sheet = c.locator("dialog.kc-ksheet");
  await expect(sheet).toBeVisible();
  const box = await sheet.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390 + 1);
  for (const b of await sheet.locator("button:visible").all()) expect((await b.boundingBox()).height).toBeGreaterThanOrEqual(40);
  for (let i = 0; i < 8; i++) await page.keyboard.press("Tab");
  expect(await page.evaluate(() => document.querySelector("kodi-card").shadowRoot.activeElement?.closest("dialog") !== null)).toBe(true);
  await shot(page, "keyboard-sheet-wide-dark");
});

test("Tabs layout on a phone: the same prompt is a group above the panes with Paste, no sheet", async ({ page }) => {
  const c = await mount(page, { keyboard: KEYBOARD, config: { layout: "tabs" } });
  const group = c.locator(".kk-kb .kc-kbd");
  await expect(group).toBeVisible();
  await expect(c.locator("dialog.kc-ksheet")).not.toBeVisible();
  await expect(group.locator("[data-ks=paste]")).toBeVisible();
  await group.locator(".kc-ks-input").fill("x");
  await group.locator("[data-ks=send]").click();
  await expect.poll(async () => (await sends(page)).at(-1)).toEqual({ action: "send_text", value: { text: "x", done: true } });
  await expect(group).toBeHidden();
  await shot(page, "keyboard-group-tabs");
});

// ---------- pinning ----------

const PIN_SETUP = `() => {
  window.store = { revision: 1, shortcuts: [{ id: "movies", title: "Movies", path: "videodb://movies/titles/", icon: "mdi:movie" }, { id: "yt", title: "YouTube", path: "plugin://plugin.video.youtube/", icon: "mdi:youtube" }] };
  window.conflicts = 0;
  return {
    "kodi_remote/home/get": () => ({ layout: { version: 1, rows: [], shortcuts: window.store.shortcuts, pinned: [] }, revision: window.store.revision }),
    "kodi_remote/home/set": (m) => {
      if (window.conflicts > 0) { window.conflicts--; window.store.revision++; throw { code: "conflict", message: "Layout changed" }; }
      if (m.revision !== window.store.revision) throw { code: "conflict", message: "Layout changed" };
      window.store = { revision: m.revision + 1, shortcuts: m.layout.shortcuts };
      return { layout: m.layout, revision: window.store.revision };
    },
    "kodi_remote/browse": (m) => ({ path: m.path, title: m.path.includes("tvshows") ? "TV shows" : "Calibration", parent: null, start: 0, total: 0, items: [] }),
  };
}`;

const sets = (page) => page.evaluate(() => window.hass.calls.filter((c) => c.type === "kodi_remote/home/set"));

async function openFolder(c, name) {
  await c.locator(".kk-head [data-btn=library]").click();
  await c.locator(".kk-p-library").getByRole("button", { name }).first().click();
}

test("Library: a pinned folder shows Pinned; Unpin removes it with the revision; Pin saves it again", async ({ page }) => {
  const c = await mount(page, { setup: PIN_SETUP });
  await openFolder(c, /YouTube/);
  const pin = c.locator(".kk-p-library .kc-search-pin");
  await expect(pin).toHaveText("Pinned");
  await expect(pin).toHaveAttribute("aria-pressed", "true");
  await shot(page, "library-pinned");
  await pin.click();
  await expect(pin).toHaveText("Pin");
  await expect(pin).toHaveAttribute("aria-pressed", "false");
  let all = await sets(page);
  expect(all).toHaveLength(1);
  expect(all[0].revision).toBe(1);
  expect(all[0].layout.version).toBe(1);
  expect(all[0].layout.shortcuts.map((s) => s.id)).toEqual(["movies"]);
  await pin.click();
  await expect(pin).toHaveText("Pinned");
  all = await sets(page);
  expect(all[1].revision).toBe(2);
  expect(all[1].layout.shortcuts.at(-1)).toEqual({ id: "calibration", title: "Calibration", path: "plugin://plugin.video.youtube/", icon: "mdi:folder" });
});

test("a revision conflict reloads and retries once; a second conflict raises a toast and keeps the state", async ({ page }) => {
  const c = await mount(page, { setup: PIN_SETUP });
  await page.evaluate(() => (window.conflicts = 1));
  await openFolder(c, /YouTube/);
  const pin = c.locator(".kk-p-library .kc-search-pin");
  await pin.click();
  await expect(pin).toHaveText("Pin");
  expect((await sets(page)).map((s) => s.revision)).toEqual([1, 2]);
  await page.evaluate(() => (window.conflicts = 2));
  await pin.click();
  await expect.poll(() => page.evaluate(() => window.toasts)).toEqual(["Layout changed"]);
  await expect(pin).toHaveText("Pin");
});

test("Kodi's own virtual folders cannot be pinned", async ({ page }) => {
  const c = await mount(page, { setup: PIN_SETUP });
  await openFolder(c, /Continue watching/);
  await expect(c.locator(".kk-p-library .kc-search-bar")).toBeVisible();
  await expect(c.locator(".kk-p-library .kc-search-pin")).toBeHidden();
});

test("a failed Send keeps the sheet and the text, and raises the toast", async ({ page }) => {
  const c = await mount(page, { keyboard: KEYBOARD, setup: `() => ({ "kodi_remote/control": (m) => { if (m.action === "send_text" && m.value.done) throw { code: "kodi_error", message: "Kodi refused the text" }; return {}; } })` });
  const sheet = c.locator("dialog.kc-ksheet");
  await sheet.locator(".kc-ks-input").fill("dune");
  await sheet.locator("[data-ks=send]").click();
  await expect.poll(() => page.evaluate(() => window.toasts)).toEqual(["Kodi refused the text"]);
  await expect(sheet).toBeVisible();
  await expect(sheet.locator(".kc-ks-input")).toHaveValue("dune");
  await expect(sheet.locator("[data-ks=send]")).toBeEnabled();
});

test("a password is never carried into the next text prompt", async ({ page }) => {
  const c = await mount(page, { keyboard: { title: "Password", type: "password", value: "" } });
  const sheet = c.locator("dialog.kc-ksheet");
  await sheet.locator(".kc-ks-input").fill("hunter2");
  await push(page, { keyboard: { title: "Name", type: "keyboard", value: "" } });
  await expect(sheet.locator(".kc-ks-hint")).toHaveText("Name");
  await expect(sheet.locator(".kc-ks-input")).toHaveValue("");
});
