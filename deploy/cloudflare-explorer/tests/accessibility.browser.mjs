// Run with npm run test:a11y after npx playwright-core install chromium --only-shell.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { after, before, test } from "node:test";
import { chromium } from "playwright-core";

const longName = "LongUnbrokenLabel".repeat(6);
const release = { id: "list", identifier: "Example list", count: 2 };
const nodes = [["a", "First entry"], ["b", "Second entry"]];
const edge = {
  id: "link", subject: "a", object: "b", subject_label: nodes[0][1], object_label: nodes[1][1],
  predicate: longName, statement_type: "NativeRelationAssertion", source_release: release.id,
};
const entries = nodes.map(([id, label]) => ({
  id, label, release: release.id, ring: "subject", status: "deprecated", relations: [edge],
  labels: [{ role: "preferred", value: label }, { role: "alternative", value: longName }],
}));
const responses = {
  "/api/facets": {
    releases: [release], rings: [], graphs: [{ role: "asserted", relationCount: 1 }],
    derivedRelations: { available: true, count: 1 }, counts: { resources: 2, statements: 1 },
  },
  "/api/agency-projection": {
    available: true, resolved: [{ source_value: "AB", org_known: true, org: "a", pref_label: longName }],
    unresolved: [{ source_value: "XY", pref_label: "Unknown", reason: "unmatched" }],
  },
  "/api/search": entries,
  "/api/overview": { nodes: [{ ...release, resources: 2, internalRelations: 1 }], edges: [] },
  "/api/release-graph": { release, nodes, edges: [[0, 1, 0, 0]], types: [edge.statement_type], predicates: [edge.predicate] },
};
const dictionary = `/?view=graph&open=a&q=${longName}`;
let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { await browser?.close(); });

async function visit(t, path, ready) {
  const page = await browser.newPage({ reducedMotion: "reduce", viewport: { width: 320, height: 800 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  // Supply a fixture at the AtlasData boundary. Serve the actual pages, styles,
  // link helpers and map code without downloading the search index.
  await page.route("**/*", route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/assets/data-layer.js") {
      return route.fulfill({ contentType: "text/javascript", body: `
        const data = ${JSON.stringify(responses)};
        window.AtlasData = { async get(path) {
          const url = new URL(path, location.origin);
          if (url.pathname === "/api/resource") return data["/api/search"].find(row => row.id === url.searchParams.get("id"));
          return data[url.pathname];
        }};
      ` });
    }
    const file = pathname.startsWith("/assets/") ? pathname : (pathname === "/" ? "/index" : pathname) + ".html";
    return route.fulfill({ path: fileURLToPath(new URL("../public" + file, import.meta.url)) });
  });
  await page.goto("http://localhost" + path);
  await page.locator(ready).first().waitFor();
  return page;
}

// Check computed values in their actual foreground/background combinations.
// Include translucent overlays, generated table labels and native label targets.
async function audit(sliderImage) {
  const failures = [];
  const rgb = value => value.match(/[\d.]+/g).map(Number);
  const blend = ([r, g, b, a = 1], base) => [r, g, b].map((v, i) => a * v + (1 - a) * base[i]);
  function surface(el) {
    if (!el) return [255, 255, 255];
    const bg = rgb(getComputedStyle(el).backgroundColor);
    return bg.length === 3 ? bg : blend(bg, surface(el.parentElement));
  }
  function luminance(color) {
    const [r, g, b] = color.map(x => x / 255).map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function contrast(kind, el, color, base, minimum, opacity = 1) {
    const [r, g, blue, alpha = 1] = rgb(color);
    const a = luminance(blend([r, g, blue, alpha * opacity], base)), b = luminance(base);
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < minimum) failures.push([kind, el.id || el.className || el.tagName, ratio]);
  }
  // The native track is invisible to getComputedStyle(input). Sample a
  // column beyond the thumb, where the inactive rail meets the paper.
  if (sliderImage) {
    const image = new Image();
    image.src = sliderImage;
    await image.decode();
    const ctx = new OffscreenCanvas(1, image.height).getContext("2d");
    ctx.drawImage(image, -Math.floor(image.width * 0.8), 0);
    const column = ctx.getImageData(0, 0, 1, image.height).data;
    const pixels = Array.from({ length: image.height }, (_, y) => [...column.slice(y * 4, y * 4 + 3)]);
    const rail = pixels.reduce((a, b) => luminance(a) < luminance(b) ? a : b);
    const slider = document.querySelector("#render-limit-range");
    contrast("track", slider, `rgb(${rail})`, surface(slider.parentElement), 3);
  }
  const links = document.querySelectorAll("nav a");
  if (links.length < 4 || !document.querySelector('nav a[href="/agencies"]')) failures.push(["navigation"]);
  for (const el of document.querySelectorAll("body *")) {
    const rect = el.getBoundingClientRect(), style = getComputedStyle(el);
    const visible = rect.width && rect.height && style.visibility === "visible" && style.opacity !== "0";
    if (el.matches("nav a") && (!visible || el.tabIndex < 0 || rect.left < 0 || rect.right > innerWidth)) {
      failures.push(["navigation", el.textContent]);
    }
    if (style.animationName !== "none" || style.transitionDuration !== "0s") failures.push(["motion", el.id]);
    if (!visible || el.matches(".sr-only")) continue;
    if (!el.matches(".skip-link") && (rect.left < -0.5 || rect.right > innerWidth + 0.5)) {
      failures.push(["overflow", el.id || el.className || el.tagName]);
    }
    function text(css) {
      if (parseFloat(css.fontSize) < 12) failures.push(["font", el.className, css.fontSize]);
      contrast("text", el, css.color, surface(el), 4.5);
    }
    if ([...el.childNodes].some(n => n.nodeType === Node.TEXT_NODE && n.textContent.trim()) ||
        el.matches('select,input[type="search"],input[type="number"]')) text(style);
    if (el.placeholder) text(getComputedStyle(el, "::placeholder"));
    const before = getComputedStyle(el, "::before");
    if (!["none", "normal"].includes(before.content)) text(before);
    if (el.matches("canvas") && parseFloat(el.getContext("2d").font) < 12) failures.push(["canvas"]);
    if (el.matches(".edge-key")) {
      contrast("graphic", el, style.borderTopColor, surface(document.querySelector("canvas")), 3, window.RefSpecGraph.mutedAlpha);
    }
    if (el.matches("a, button, input, select, summary")) {
      const target = el.type === "checkbox" ? el.labels[0] : el;
      const { width, height } = target.getBoundingClientRect();
      if (width < 44 || height < 44) failures.push(["target", el.id || el.className, width, height]);
    }
    if (el.matches("a, button, input, select, .search-form, .graph-tools")) {
      for (const side of ["Top", "Right", "Bottom", "Left"]) {
        if (parseFloat(style[`border${side}Width`])) {
          const color = style[`border${side}Color`];
          contrast("border", el, color, surface(el.parentElement), 3);
          if (color !== style.backgroundColor) contrast("border", el, color, surface(el), 3);
        }
      }
    }
  }
  if (document.documentElement.scrollWidth > innerWidth) failures.push(["overflow", "page"]);
  return failures;
}

for (const [name, path, ready] of [
  ["dictionary", dictionary, '[data-graph="a"] canvas'],
  ["agencies", "/agencies", "#resolved-body td"],
  ["official list", "/release?id=list", "#status"],
]) {
  test(`${name} keeps text, controls and primary navigation accessible across breakpoints`, async t => {
    const page = await visit(t, path, ready);
    await page.evaluate(() => document.querySelectorAll("details").forEach(d => { d.open = true; }));
    await page.locator(".graph-picker select").first().waitFor({ state: name === "agencies" ? "detached" : "visible" });
    for (const width of [320, 390, 680, 681, 820, 821, 1280]) {
      await page.setViewportSize({ width, height: 800 });
      assert.deepEqual(await page.evaluate(audit), [], `${name} at ${width}px`);
    }
    await page.setViewportSize({ width: 320, height: 800 });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.locator(".skip-link").focus();
    await page.locator(".skip-link").hover();
    assert.deepEqual(await page.evaluate(audit), []);
    await page.locator('nav a[href="/agencies"]').click();
    await page.locator("#resolved-body td").first().waitFor();
  });
}

test("the rendered slider rail contrasts with the toolbar and retains native arrow keys", async t => {
  const page = await visit(t, dictionary, "#render-limit-range");
  const slider = page.locator("#render-limit-range");
  const inspect = async () => page.evaluate(audit, "data:image/png;base64," + (await slider.screenshot()).toString("base64"));
  assert.deepEqual(await inspect(), []);
  const value = Number(await slider.inputValue());
  await slider.press("ArrowRight");
  assert.equal(Number(await slider.inputValue()), value + 1);
  await slider.blur();
  await page.addStyleTag({ content: "#render-limit-range { --control: var(--rule); }" });
  assert.ok((await inspect()).some(([kind]) => kind === "track"));
});

test("checkbox labels work at their edges and map buttons show keyboard focus", async t => {
  const page = await visit(t, dictionary, '[data-graph="a"] canvas');
  const label = page.locator("label.filter").first();
  const checkbox = label.locator("input");
  assert.equal(await checkbox.isChecked(), true);
  await label.click({ position: { x: 3, y: 3 } });
  assert.equal(await checkbox.isChecked(), false);
  await page.locator("#render-limit-range").press("Tab");
  const zoom = page.locator(".graph-tools button").first();
  assert.ok(await zoom.evaluate(el => {
    const style = getComputedStyle(el);
    return el.matches(":focus-visible") && style.outlineStyle !== "none" &&
      parseFloat(style.outlineOffset) <= -parseFloat(style.outlineWidth);
  }));
});

test("planted regressions are detected even when the page clips overflow", async t => {
  const page = await visit(t, dictionary, '[data-graph="a"] canvas');
  await page.addStyleTag({ content: `
    :root { --control: var(--rule-strong); --faint: #aaa; }
    .brand-eyebrow { font-size: 11px; }
    .graph-tools button { min-width: 0; width: 36px; }
    nav a[href="/agencies"] { display: none; }
    .page-main { width: 120vw; }
    .chip-btn { transition: opacity 120ms !important; }
    .edge-key { border-color: var(--rule); }
  ` });
  const failures = await page.evaluate(audit);
  assert.deepEqual([...new Set(failures.map(([kind]) => kind))].sort(),
    ["border", "font", "graphic", "motion", "navigation", "overflow", "target", "text"]);
});

test("keyboard users can open lists, entries and connections, then return to the controls", async t => {
  const page = await visit(t, dictionary, '[data-graph="a"] canvas');
  await page.locator("nav a").first().focus();
  await page.keyboard.press("/");
  assert.equal(await page.locator("nav a:focus").count(), 1);
  await page.keyboard.press("Control+/");
  assert.equal(await page.locator("#search:focus").count(), 1);
  await page.locator('[data-graph="atlas-overview"] canvas').hover();
  assert.equal(await page.locator("#tooltip.visible").count(), 1);
  assert.deepEqual(await page.evaluate(audit), []);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#tooltip.visible").count(), 0);
  async function open(selector, index) {
    const picker = page.locator(selector);
    await picker.locator("summary").press("Enter");
    await picker.locator("select").selectOption({ index });
    await picker.locator("button").press("Enter");
  }
  await open('[data-graph="atlas-overview"] details', 0);
  await page.locator('#detail:focus a[href^="/release"]').waitFor();
  await open('[data-graph="a"] details', 2);
  await page.locator("#relation-back").waitFor();
  assert.deepEqual(await page.evaluate(audit), []);
  await page.locator("#relation-back").press("Enter");
  assert.equal(await page.locator("#detail:focus").count(), 1);
  await open('[data-graph="a"] details', 1);
  await page.getByRole("heading", { name: "Second entry" }).waitFor();
  await page.locator('[data-graph="a"] [data-action="remove"]').press("Enter");
  assert.equal(await page.locator("#fit-all:focus").count(), 1);
  await page.locator("#hide-graph").press("Enter");
  assert.equal(await page.locator("#toggle-graph:focus").count(), 1);
  await page.goto("http://localhost/release?id=list");
  await open(".graph-picker", 0);
  await page.locator("#inspector-close:focus").waitFor();
  assert.deepEqual(await page.evaluate(audit), []);
  await page.locator(".connection").press("Enter");
  assert.equal(await page.locator("#inspector-close:focus").count(), 1);
  await page.locator("#detail-goto").press("Enter");
  await page.getByRole("heading", { name: "Second entry" }).waitFor();
  assert.equal(await page.locator("#inspector-close:focus").count(), 1);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#inspector").isVisible(), false);
  assert.equal(await page.locator(".graph-picker summary:focus").count(), 1);
});
