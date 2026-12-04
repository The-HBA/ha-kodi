// Stylesheets for a card's shadow root: tokens and shared components, loaded once and shared.
const sheets = new Map();

async function load(name) {
  const text = await (await fetch(new URL(name, import.meta.url))).text();
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(text);
  return sheet;
}

/** Adopt the shared sheets plus the card's own CSS text into a shadow root. */
export async function adoptStyles(root, ownCss) {
  for (const name of ["tokens.css", "components.css"]) {
    if (!sheets.has(name)) sheets.set(name, load(name));
  }
  const shared = await Promise.all([...sheets.values()]);
  const own = new CSSStyleSheet();
  own.replaceSync(ownCss);
  root.adoptedStyleSheets = [...shared, own];
}
