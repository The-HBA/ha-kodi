// Browser tests of <kodi-remote-card> against the fake hass (390 x 844). Screenshots go to screenshots-out/.
import { expect, test } from "@playwright/test";

const SHOTS = "screenshots-out";
const shot = (page, name) => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const KEYBOARD = { title: "Enter search string", type: "keyboard", value: "" };

async function mount(page, kind = "playing", { keyboard = null, dark = false, config, handlers } = {}) {
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(
    ([k, kb, d, c]) => window.mountCard({ state: { ...window.fixtures.kodiState(k), keyboard: kb }, dark: d, config: c }),
    [kind, keyboard, dark, config || {}],
  );
  await expect(page.locator("kodi-remote-card .krc-card")).toBeVisible();
}

const push = (page, kind, keyboard = null, extra = {}) =>
  page.evaluate(([k, kb, e]) => window.hass.push("kodi_remote/subscribe", { state: { ...window.fixtures.kodiState(k), keyboard: kb, ...e } }), [kind, keyboard, extra]);

const controlCalls = (page) =>
  page.evaluate(() => window.hass.calls.filter((c) => c.type === "kodi_remote/control").map(({ action, value, device_id }) => ({ action, value, device_id })));

const count = (page, action) => controlCalls(page).then((l) => l.filter((x) => x.action === action).length);
// Wait until at least `n` calls of `action` arrived (a repeat needs time; a loaded machine needs more).
const reach = (page, action, n) => expect.poll(() => count(page, action), { timeout: 10000 }).toBeGreaterThanOrEqual(n);

const fits = (page) =>
  page.evaluate(() => {
    const c = document.querySelector("kodi-remote-card");
    const card = c.shadowRoot.querySelector(".krc-card");
    const r = card.getBoundingClientRect();
    return {
      noScroll: document.documentElement.scrollHeight <= window.innerHeight,
      bottom: r.bottom <= window.innerHeight,
      wide: card.scrollWidth <= card.clientWidth && document.documentElement.scrollWidth <= window.innerWidth,
    };
  });

test("remote tab: pinned folders, d-pad, keys and volume fit 390 x 844 without scrolling", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".krc-state")).toHaveText("Playing · The Odyssey");
  await expect(c.locator(".kc-remote-short .ks-short button")).toHaveCount(6);
  await expect(c.locator(".ks-pad button")).toHaveCount(5);
  await expect(c.locator(".kc-remote-vol .val")).toHaveText("80 %");
  expect(await fits(page)).toEqual({ noScroll: true, bottom: true, wide: true });
  for (const b of await c.locator("button").all()) {
    const box = await b.boundingBox();
    if (box) expect(box.height).toBeGreaterThanOrEqual(39); // buttons of the hidden Search and Library tabs have no box
  }
  await shot(page, "remote-light");
});

test("dark theme", async ({ page }) => {
  await mount(page, "playing", { dark: true });
  await expect(page.locator("kodi-remote-card .ks-pad")).toBeVisible();
  await shot(page, "remote-dark");
});

test("every key sends its control action to the box", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".ks-pad")).toBeVisible();
  const keys = ["up", "down", "left", "right", "select", "back", "home", "context_menu", "info", "osd", "fullscreen", "mute", "volume_down", "volume_up"];
  for (const k of keys) await c.locator(`[data-key=${k}]`).click();
  const calls = await controlCalls(page);
  expect(calls).toEqual(keys.map((action) => ({ action, value: undefined, device_id: "dev1" })));
});

test("a shortcut opens its folder on the TV in the right window", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  const buttons = c.locator(".ks-short button");
  await expect(buttons.nth(3)).toContainText("Calibration & Tests");
  await buttons.nth(0).click();
  await buttons.nth(2).click();
  await buttons.nth(3).click();
  expect(await controlCalls(page)).toEqual([
    { action: "activate_window", value: { window: "videos", parameters: ["videodb://movies/titles/"] }, device_id: "dev1" },
    { action: "activate_window", value: { window: "music", parameters: ["musicdb://albums/"] }, device_id: "dev1" },
    { action: "activate_window", value: { window: "videos", parameters: ["plugin://plugin.video.jellyfin/?mode=browse&id=9"] }, device_id: "dev1" },
  ]);
  const get = await page.evaluate(() => window.hass.calls.filter((x) => x.type === "kodi_remote/home/get"));
  expect(get).toEqual([{ type: "kodi_remote/home/get", device_id: "dev1" }]);
});

test("holding an arrow or volume key repeats; a tap sends once", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  await c.locator("[data-key=down]").click();
  expect((await controlCalls(page)).length).toBe(1);
  const box = await c.locator("[data-key=volume_up]").boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await reach(page, "volume_up", 5);
  await page.mouse.up();
  const n = await count(page, "volume_up");
  await page.waitForTimeout(500);
  expect((await controlCalls(page)).filter((x) => x.action === "volume_up").length).toBe(n);
  // select does not repeat
  const ok = await c.locator("[data-key=select]").boundingBox();
  await page.mouse.move(ok.x + ok.width / 2, ok.y + ok.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(900); // past the repeat delay: nothing yet, select sends on release
  expect(await count(page, "select")).toBe(0);
  await page.mouse.up();
  await expect.poll(() => count(page, "select")).toBe(1);
  await page.waitForTimeout(300);
  expect(await count(page, "select")).toBe(1);
});

test("a held key keeps repeating while volume events arrive, and stops when the card is removed", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  const box = await c.locator("[data-key=volume_up]").boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await reach(page, "volume_up", 2);
  await push(page, "playing", null, { volume: { level: 85, muted: false } });
  await expect(c.locator(".kc-remote-vol .val")).toHaveText("85 %");
  const before = (await controlCalls(page)).length;
  await expect.poll(async () => (await controlCalls(page)).length, { timeout: 10000 }).toBeGreaterThan(before);
  await page.evaluate(() => document.querySelector("kodi-remote-card").remove());
  await page.mouse.up();
  const after = (await controlCalls(page)).length;
  await page.waitForTimeout(500);
  expect((await controlCalls(page)).length).toBe(after);
});

test("volume row shows level and muted state", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  await push(page, "playing", null, { volume: { level: 35, muted: true } });
  await expect(c.locator(".kc-remote-vol .val")).toHaveText("Muted");
  await expect(c.locator("[data-key=mute]")).toHaveAttribute("aria-label", "Unmute");
  await push(page, "playing", null, { volume: { level: 35, muted: false } });
  await expect(c.locator(".kc-remote-vol .val")).toHaveText("35 %");
  await expect(c.locator(".kc-remote-vol .sl i")).toHaveCSS("width", /^\d/);
});

test("keyboard prompt: shown, hides the shortcuts, sends the text, goes away", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".kc-remote-short")).toBeVisible();
  await push(page, "playing", KEYBOARD);
  const kb = c.locator(".kc-keyboard");
  await expect(kb).toBeVisible();
  await expect(kb.locator(".kc-keyboard-title")).toHaveText("Enter search string");
  await expect(c.locator(".kc-remote-short")).toHaveCount(0);
  await expect(c.locator(".ks-pad")).toBeVisible();
  expect(await fits(page)).toEqual({ noScroll: true, bottom: true, wide: true });
  await kb.locator("input").fill("blade runner");
  // a state event while typing does not wipe the text
  await push(page, "playing", KEYBOARD);
  await expect(kb.locator("input")).toHaveValue("blade runner");
  await shot(page, "remote-keyboard-light");
  await kb.locator("[data-kb=send]").click();
  expect((await controlCalls(page)).at(-1)).toEqual({ action: "send_text", value: { text: "blade runner", done: true }, device_id: "dev1" });
  await push(page, "playing", null);
  await expect(c.locator(".kc-keyboard")).toHaveCount(0);
  await expect(c.locator(".kc-remote-short")).toBeVisible();
});

test("keyboard prompt: Enter sends, Cancel presses Back, a prefilled value and a password prompt", async ({ page }) => {
  await mount(page, "playing", { keyboard: { title: "Name", type: "keyboard", value: "start" } });
  const c = page.locator("kodi-remote-card");
  const input = c.locator(".kc-keyboard input");
  await expect(input).toHaveValue("start");
  await input.fill("two words");
  await input.press("Enter");
  await c.locator("[data-kb=cancel]").click();
  expect((await controlCalls(page)).map((x) => [x.action, x.value])).toEqual([["send_text", { text: "two words", done: true }], ["back", undefined]]);
  await push(page, "playing", { title: "Password", type: "password", value: "" });
  await expect(c.locator(".kc-keyboard input")).toHaveAttribute("type", "password");
  await push(page, "playing", { title: "Count", type: "number", value: "" });
  await expect(c.locator(".kc-keyboard input")).toHaveAttribute("inputmode", "numeric");
});

test("off: a note, dimmed controls, power button usable, no keys sent", async ({ page }) => {
  await mount(page, "off");
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".krc-state")).toHaveText("Off · not reachable");
  await expect(c.locator(".krc-off")).toContainText("not reachable");
  await expect(c.locator(".krc-card")).toHaveClass(/is-off/);
  await expect(c.locator("[data-key=up]")).toHaveCSS("pointer-events", "none");
  await c.locator("[data-act=power]").click();
  const calls = await page.evaluate(() => window.hass.calls.filter((x) => x.type === "call_service"));
  expect(calls).toEqual([{ type: "call_service", domain: "media_player", service: "turn_on", data: { entity_id: "media_player.living_room_kodi" } }]);
  await c.locator("[data-key=up]").dispatchEvent("click");
  expect(await controlCalls(page)).toEqual([]);
  await shot(page, "remote-off-light");
  await push(page, "playing");
  await expect(c.locator(".krc-off")).toHaveCount(0);
  await expect(c.locator(".krc-card")).not.toHaveClass(/is-off/);
});

test("idle player still shows the remote", async ({ page }) => {
  await mount(page, "idle");
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".krc-state")).toHaveText("Idle");
  await c.locator("[data-key=select]").click();
  expect((await controlCalls(page)).map((x) => x.action)).toEqual(["select"]);
});

test("an entity that is not a Kodi Remote player shows a note and subscribes to nothing", async ({ page }) => {
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(() => window.mountCard({ entity: "media_player.other", device: null }));
  await expect(page.locator("kodi-remote-card .ks-note.error")).toContainText("is not a Kodi Remote player");
  expect(await page.evaluate(() => window.hass.calls.filter((c) => c.type === "kodi_remote/subscribe").length)).toBe(0);
});

test("two cards on two boxes keep separate state and targets", async ({ page }) => {
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(async () => {
    await window.mountCard({ state: window.fixtures.kodiState("playing"), config: { friendlyName: "Living room" } });
    await window.mountCard({ state: { ...window.fixtures.kodiState("off") }, entity: "media_player.bedroom_kodi", device: "dev2", append: true, config: { friendlyName: "Bedroom" } });
  });
  const cards = page.locator("kodi-remote-card");
  await expect(cards.nth(0).locator(".krc-state")).toHaveText("Playing · The Odyssey");
  await expect(cards.nth(1).locator(".krc-state")).toHaveText("Off · not reachable");
  await cards.nth(0).locator("[data-key=home]").click();
  await page.evaluate(() => window.hasses[1].push("kodi_remote/subscribe", { state: window.fixtures.kodiState("paused") }));
  await expect(cards.nth(1).locator(".krc-state")).toHaveText("Paused · The Odyssey");
  await cards.nth(1).locator("[data-key=info]").click();
  const sent = await page.evaluate(() => window.hasses.map((h) => h.calls.filter((c) => c.type === "kodi_remote/control").map((c) => [c.action, c.device_id])));
  expect(sent).toEqual([[["home", "dev1"]], [["info", "dev2"]]]);
  // the first card's keyboard prompt does not show on the second
  await page.evaluate((kb) => window.hasses[0].push("kodi_remote/subscribe", { state: { ...window.fixtures.kodiState("playing"), keyboard: kb } }), KEYBOARD);
  await expect(cards.nth(0).locator(".kc-keyboard")).toBeVisible();
  await expect(cards.nth(1).locator(".kc-keyboard")).toHaveCount(0);
  await shot(page, "remote-two-cards");
});

test("removing the card unsubscribes; events after that change nothing", async ({ page }) => {
  await mount(page);
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".krc-state")).toHaveText("Playing · The Odyssey");
  await page.evaluate(() => {
    window.__card = document.querySelector("kodi-remote-card");
    window.__card.remove();
  });
  expect(await page.evaluate(() => window.hass.unsubscribed)).toBe(1);
  await push(page, "paused");
  expect(await page.evaluate(() => window.__card.shadowRoot.querySelector(".krc-state").textContent)).toBe("Playing · The Odyssey");
  // put it back: it subscribes again
  await page.evaluate(() => document.getElementById("root").append(window.__card));
  await expect.poll(() => page.evaluate(() => window.hass.calls.filter((c) => c.type === "kodi_remote/subscribe").length)).toBe(2);
});

test("a subscription that resolves after removal is ended at once", async ({ page }) => {
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  const unsubscribed = await page.evaluate(async () => {
    await window.mountCard({});
    const card = window.card;
    const hass = window.hass;
    card.remove();
    hass.unsubscribed = 0;
    let release;
    hass.connection.subscribeMessage = () => new Promise((resolve) => (release = () => resolve(() => (hass.unsubscribed += 1))));
    document.getElementById("root").append(card);
    await new Promise((r) => setTimeout(r, 50));
    card.remove();
    release();
    await new Promise((r) => setTimeout(r, 50));
    return hass.unsubscribed;
  });
  expect(unsubscribed).toBe(1);
});

test("Kodi-provided text is escaped: shortcut titles, keyboard prompt, item title", async ({ page }) => {
  const evil = `<img src=x onerror="window.__pwned=1">`;
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(async (e) => {
    const item = window.fixtures.item({ title: e });
    await window.mountCard({
      state: { ...window.fixtures.kodiState("playing", { item }), keyboard: { title: e, type: "keyboard", value: e } },
      handlers: { "kodi_remote/home/get": () => ({ layout: { shortcuts: [{ id: "x", title: e, path: "videodb://x/", icon: "mdi:movie" }] } }) },
      config: { friendlyName: e },
    });
  }, evil);
  const c = page.locator("kodi-remote-card");
  await expect(c.locator(".kc-keyboard")).toBeVisible();
  await expect(c.locator(".kc-keyboard-title")).toHaveText(evil);
  await expect(c.locator(".kc-keyboard input")).toHaveValue(evil);
  await expect(c.locator(".krc-head b")).toHaveText(evil);
  await push(page, "playing", null, { player: { ...(await page.evaluate(() => window.fixtures.kodiState("playing").player)), item: await page.evaluate((e) => window.fixtures.item({ title: e }), evil) } });
  await expect(c.locator(".kc-remote-short")).toContainText(evil);
  await expect(c.locator("img[src=x]")).toHaveCount(0);
  expect(await page.evaluate(() => window.__pwned)).toBeUndefined();
});

test("a failing home/get leaves the remote working without shortcuts", async ({ page }) => {
  await mount(page, "playing", { handlers: {} });
  await page.evaluate(async () => {
    window.hass.callWS = async (msg) => {
      window.hass.calls.push(msg);
      if (msg.type === "kodi_remote/home/get") throw { code: "not_found", message: "gone" };
      return {};
    };
    window.card.remove();
    document.getElementById("root").append(window.card);
  });
  await push(page, "playing");
  await page.locator("kodi-remote-card [data-key=home]").click();
  await expect(page.locator("kodi-remote-card .kc-remote-short")).toHaveCount(0);
  expect((await controlCalls(page)).at(-1).action).toBe("home");
});

test("a failed control command shows the error", async ({ page }) => {
  await mount(page);
  await page.evaluate(() => {
    window.hass.callWS = async () => { throw { code: "kodi_error", message: "Kodi refused" }; };
  });
  await page.locator("kodi-remote-card [data-key=back]").click();
  await expect(page.locator("kodi-remote-card .krc-error")).toContainText("Kodi refused");
});

test("editor: choose the player", async ({ page }) => {
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  const config = await page.evaluate(async () => {
    const ed = document.createElement("kodi-remote-card-editor");
    document.body.append(ed);
    ed.hass = { states: { "media_player.a": { attributes: { friendly_name: "A" } }, "media_player.b": { attributes: {} } }, entities: { "media_player.a": { platform: "kodi_remote" } } };
    ed.setConfig({ type: "custom:kodi-remote-card", entity: "" });
    let got;
    ed.addEventListener("config-changed", (e) => (got = e.detail.config));
    const sel = ed.shadowRoot.querySelector("select");
    sel.value = "media_player.a";
    sel.dispatchEvent(new Event("change"));
    return got;
  });
  expect(config).toEqual({ type: "custom:kodi-remote-card", entity: "media_player.a" });
});

// Synthetic pointer events on one key of the card.
const pointer = (page, key, type, pointerType = "touch") =>
  page.evaluate(
    ([k, t, pt]) => {
      const el = document.querySelector("kodi-remote-card").shadowRoot.querySelector(`[data-key=${k}]`);
      el.dispatchEvent(new PointerEvent(t, { pointerType: pt, pointerId: 7, button: 0, bubbles: true, composed: true }));
    },
    [key, type, pointerType],
  );
const actions = async (page) => (await controlCalls(page)).map((x) => x.action);

test("touch: a scroll (pointercancel) sends nothing, a tap sends once, a hold repeats", async ({ page }) => {
  await mount(page);
  await expect(page.locator("kodi-remote-card .ks-pad")).toBeVisible();
  await pointer(page, "down", "pointerdown");
  await pointer(page, "down", "pointercancel");
  await page.waitForTimeout(700);
  expect(await actions(page)).toEqual([]);
  await pointer(page, "down", "pointerdown");
  expect(await actions(page)).toEqual([]);
  await pointer(page, "down", "pointerup");
  await page.waitForTimeout(700);
  expect(await actions(page)).toEqual(["down"]);
  await pointer(page, "volume_up", "pointerdown");
  await reach(page, "volume_up", 4);
  await pointer(page, "volume_up", "pointerup");
  const n = await count(page, "volume_up");
  await page.waitForTimeout(400);
  expect(await count(page, "volume_up")).toBe(n);
});

test("a mouse hold stops on pointercancel and on window blur", async ({ page }) => {
  await mount(page);
  await expect(page.locator("kodi-remote-card .ks-pad")).toBeVisible();
  for (const stopper of ["cancel", "blur", "hidden"]) {
    await pointer(page, "left", "pointerdown", "mouse");
    await reach(page, "left", 2);
    if (stopper === "cancel") await pointer(page, "left", "pointercancel", "mouse");
    else if (stopper === "blur") await page.evaluate(() => window.dispatchEvent(new Event("blur")));
    else {
      await page.evaluate(() => {
        Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
        document.dispatchEvent(new Event("visibilitychange"));
      });
    }
    const n = (await actions(page)).length;
    await page.waitForTimeout(400);
    expect((await actions(page)).length).toBe(n);
    await page.evaluate(() => delete document.hidden);
    await page.evaluate(() => (window.hass.calls.length = 0));
  }
});

test("shortcuts: library://music opens the music window; our own kodi_remote:// paths and unknown schemes", async ({ page }) => {
  await page.goto("/tests/frontend/remote.html");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
  await page.evaluate(() =>
    window.mountCard({
      state: window.fixtures.kodiState("playing"),
      handlers: {
        "kodi_remote/home/get": () => ({
          layout: {
            shortcuts: [
              { id: "a", title: "Library music", path: "library://music/albums.xml", icon: null },
              { id: "b", title: "Continue", path: "kodi_remote://continue", icon: null },
              { id: "c", title: "Odd scheme", path: "foo://bar/", icon: null },
            ],
          },
        }),
      },
    }),
  );
  const buttons = page.locator("kodi-remote-card .ks-short button");
  await expect(buttons).toHaveCount(2);
  await buttons.nth(0).click();
  await buttons.nth(1).click();
  expect((await controlCalls(page)).map((x) => x.value)).toEqual([
    { window: "music", parameters: ["library://music/albums.xml"] },
    { window: "videos", parameters: ["foo://bar/"] },
  ]);
});

test("keyboard: Enter on an empty box sends an empty text; password prompts are not prefilled", async ({ page }) => {
  await mount(page, "playing", { keyboard: { title: "Name", type: "keyboard", value: "old" } });
  const c = page.locator("kodi-remote-card");
  await c.locator(".kc-keyboard input").fill("");
  await c.locator(".kc-keyboard input").press("Enter");
  expect((await controlCalls(page)).at(-1).value).toEqual({ text: "", done: true });
  await expect(c.locator(".kc-keyboard input")).toHaveAttribute("dir", "auto");
  await push(page, "playing", { title: "Password", type: "password", value: "secret" });
  await expect(c.locator(".kc-keyboard input")).toHaveValue("");
});
