import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const PUBLIC_DIR = path.join(ROOT, "public");
const require = createRequire(import.meta.url);
const Links = require(path.join(PUBLIC_DIR, "assets/reference-links.js"));

const HTML_PAGES = ["index.html", "agencies.html", "release.html"];
const readPublic = (rel) => fs.readFileSync(path.join(PUBLIC_DIR, rel), "utf8");
const stripScriptsAndStyles = (html) =>
  html
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/<style[\s\S]*?<\/style>/gi, "")
    .replace(/<!--[\s\S]*?-->/g, "");

function extractHeaderNavLinks(html) {
  const navMatch = html.match(/<nav\b[^>]*aria-label="Primary navigation"[^>]*>([\s\S]*?)<\/nav>/i);
  assert.ok(navMatch, "expected primary <nav> element");
  return [...navMatch[1].matchAll(/<a\b[^>]*>/gi)].map((m) => m[0]);
}

function extractInlineScripts(html) {
  return [...html.matchAll(/<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)].map((m) => m[1]);
}

test("all explorer pages use light warm-paper scheme, shared assets, and <= 5 header nav items", () => {
  for (const page of HTML_PAGES) {
    const html = readPublic(page);
    assert.match(html, /<meta\s+name="color-scheme"\s+content="light"\s*>/i, `${page} must declare light color-scheme`);
    assert.doesNotMatch(html, /content="dark"/i, `${page} must not declare dark color-scheme`);
    assert.doesNotMatch(html, /#09100e/i, `${page} must not keep legacy dark canvas background`);
    assert.match(html, /href="\/assets\/reference-dictionary\.css"/, `${page} must load shared CSS`);
    assert.match(html, /src="\/assets\/reference-links\.js"/, `${page} must load shared link helper`);
    assert.match(html, /src="\/assets\/data-layer\.js"/, `${page} must preserve AtlasData client`);
    assert.doesNotMatch(html, /#\/entity\/atlas-concept\//i, `${page} must never emit legacy atlas-concept routes`);
    assert.doesNotMatch(html, /Up to date/i, `${page} must obey Silence = Healthy Default`);

    const navLinks = extractHeaderNavLinks(html);
    assert.ok(navLinks.length >= 2 && navLinks.length <= 5, `${page} nav link count ${navLinks.length} must be <= 5`);
  }
});

test("warm-paper stylesheet enforces archival tokens, 44px touch targets, and 390px mobile overflow guards", () => {
  const css = readPublic("assets/reference-dictionary.css");
  assert.match(css, /color-scheme:\s*light;/);
  assert.match(css, /--paper:\s*#fbf8f3;/i);
  assert.match(css, /--paper-sunk:\s*#f5efe6;/i);
  assert.match(css, /--ink:\s*#1c1917;/i);
  assert.match(css, /overflow-x:\s*clip;/);
  assert.match(css, /min-height:\s*44px;/);
  assert.match(css, /\.agency-strip-head a\s*\{[^}]*min-height:\s*44px;/);
  assert.match(css, /\.evidence-row a\s*\{[^}]*min-height:\s*44px;/);
  assert.match(css, /#render-limit-range\s*\{[^}]*min-height:\s*44px;/);
  assert.match(css, /table\.dict-table tbody td\s*\{[^}]*overflow-wrap:\s*anywhere;/);
  assert.match(css, /@media\s*\(max-width:\s*820px\)/);
  assert.match(css, /@media\s*\(max-width:\s*680px\)/);
  assert.match(css, /details\.technical/);
  assert.doesNotMatch(css, /#09100e/i);
});

test("index.html opens to search-first Reference Dictionary with hidden graph toggle and tucked technical details", () => {
  const html = readPublic("index.html");
  assert.match(html, /Look up a federal agency, popular law, or official policy topic/);
  assert.doesNotMatch(html, /No neighborhoods open/i);
  assert.match(html, /id="toggle-graph"[^>]*aria-expanded="false"[^>]*>Explore graph view<\/button>/);
  assert.match(html, /id="graph-drawer"[^>]*\bhidden\b/);
  assert.match(html, /window\.AtlasData\.get/);
  assert.match(html, /\/api\/agency-projection\?q=/);
  assert.match(html, /\/api\/search\?/);
  assert.match(html, /<details class="technical">\s*<summary>Technical details<\/summary>/);
  // P1 #4: ?iri= and ?view=graph deep links
  assert.match(html, /params\.get\("open"\)\s*\|\|\s*params\.get\("iri"\)/);
  assert.match(html, /params\.get\("view"\)\s*===\s*"graph"/);
  assert.match(html, /if\s*\(wantGraph\)\s*await\s+addGraph\(openTarget\)/);
  // P2 #6: retryable overview failure preserves structured #graph-empty markup
  assert.match(html, /app\.overviewLoaded\s*=\s*false;/);
  assert.match(html, /Could not load overview map/);
  assert.match(html, /releaseIdentifier:\s*releaseNames\.get\(resource\.release\)/);

  // Strip scripts and the hidden graph drawer to verify zero ontologist jargon leaks into default view.
  const withoutScripts = stripScriptsAndStyles(html);
  const visibleDefault = withoutScripts.replace(/<section class="graph-drawer"[\s\S]*?<\/section>/i, "");
  assert.doesNotMatch(visibleDefault, /NativeRelationAssertion/);
  assert.doesNotMatch(visibleDefault, /CrossRingRelationAssertion/);
  assert.doesNotMatch(visibleDefault, /MappingAssertion/);
  assert.doesNotMatch(visibleDefault, /SourceAssignment/);
  assert.doesNotMatch(visibleDefault, /urn:ref:/);
});

test("agencies.html and release.html tuck technical internals under Technical details and wire outbound links", () => {
  for (const page of ["agencies.html", "release.html"]) {
    const html = readPublic(page);
    assert.match(html, /<details class="technical">\s*<summary>Technical details<\/summary>/, `${page} must tuck technical details`);
    assert.match(html, /Links\.buildOutboundLinks\(/, `${page} must render shared outbound links`);
    assert.match(html, /<a class="skip-link" href="#main-content">/, `${page} must include skip link`);
    assert.match(html, /id="main-content"/, `${page} must define main-content landmark`);
    const visibleDefault = stripScriptsAndStyles(html);
    assert.doesNotMatch(visibleDefault, /NativeRelationAssertion/);
    assert.doesNotMatch(visibleDefault, /CrossRingRelationAssertion/);
    assert.doesNotMatch(visibleDefault, /REF-038/);
  }
  const agencies = readPublic("agencies.html");
  assert.match(agencies, /data-label="Code"/);
  assert.match(agencies, /data-label="Agency &amp; links"/);
  assert.match(agencies, /data-label="Status &amp; reason"/);
  assert.match(agencies, /encodeURIComponent\(row\.pref_label \?\? ""\)/);
  assert.match(agencies, /const parentLabels = new Map\(\);/);
  assert.match(agencies, /parentLabel \? esc\(parentLabel\) : "—"/);
  assert.doesNotMatch(agencies, /data-label="Parent organization">\$\{row\.parent_org/);
  assert.match(agencies, /Parent organization identifier/);
  assert.match(agencies, /\/api\/agency-projection\?q=/);
  const release = readPublic("release.html");
  assert.match(release, /releaseIdentifier:\s*releaseNames\.get\(resource\.release\)/);
});

test("inline scripts and shared JS files have valid syntax", () => {
  for (const page of HTML_PAGES) {
    const scripts = extractInlineScripts(readPublic(page));
    assert.ok(scripts.length >= 1, `${page} must include inline controller script`);
    for (const [idx, code] of scripts.entries()) {
      assert.doesNotThrow(() => new vm.Script(code, { filename: `${page}#script-${idx}` }));
    }
  }
  for (const asset of ["assets/reference-links.js", "assets/data-layer.js", "assets/graph.js"]) {
    assert.doesNotThrow(() => new vm.Script(readPublic(asset), { filename: asset }));
  }
});

test("reference-links.js routes concepts, agencies, and popular acts to canonical sister-site URLs", () => {
  assert.equal(Links.toTopicSlug("Health & Human Services"), "health-and-human-services");
  assert.equal(Links.toTopicSlug("  Science, Technology, Communications! "), "science-technology-communications");
  assert.equal(Links.isExcludedPolicyAreaLabel("Commemorations"), true);
  assert.equal(Links.isExcludedPolicyAreaLabel(" Private Legislation "), true);
  assert.equal(Links.isExcludedPolicyAreaLabel("Health"), false);

  // All 6 SpicyGov-backed topic schemes route to #/topic/<slug>.
  for (const [release, id, label, slug] of [
    ["crs-policy-areas-2026", "urn:ref:crs-policy-areas:health", "Health", "health"],
    ["crs-legislative-subject-terms-2026", "urn:ref:crs-subject:1", "Air quality", "air-quality"],
    ["federal-register-api-topics-2026", "urn:ref:fr-topic:1", "Water supply", "water-supply"],
    ["urn:ref:federal-register-thesaurus:2025-04-01:reference-resource-release:v1", "urn:ref:frt:1", "Food labeling", "food-labeling"],
    ["gao-topics-2026", "urn:ref:gao-topic:1", "Energy", "energy"],
    ["lda-general-issue-codes-2026", "urn:ref:lda:1", "Taxes", "taxes"],
  ]) {
    const out = Links.buildOutboundLinks({ id, label, release, ring: "subject" });
    assert.equal(out.kind, "concept", `${release} should classify as concept`);
    assert.equal(out.spicyGov.href, `https://spicygov.ai/#/topic/${slug}`);
    assert.equal(out.spicyGov.label, "See live bills, rules & audits on SpicyGov →");
    assert.equal(out.spicyRegs.href, `https://app.spicy-regs.dev/search?q=${encodeURIComponent(label)}`);
    assert.equal(out.spicyRegs.label, "See open dockets on SpicyRegs →");
    assert.doesNotMatch(out.spicyGov.href, /atlas-concept/);
  }

  // Excluded non-scheme CRS policy areas fall back to #/search?q=.
  for (const excluded of ["Commemorations", "Private Legislation"]) {
    const out = Links.buildOutboundLinks({
      id: "urn:ref:crs-policy-areas:" + Links.toTopicSlug(excluded),
      label: excluded,
      release: "crs-policy-areas-2026",
      ring: "subject",
    });
    assert.equal(out.spicyGov.href, `https://spicygov.ai/#/search?q=${encodeURIComponent(excluded)}`);
    assert.doesNotMatch(out.spicyGov.href, /#\/topic\//);
  }

  // International and non-US-topic vocabularies fall back to #/search?q=.
  for (const [release, label] of [
    ["mesh-descriptors-2026", "Asthma"],
    ["elsst-2026", "Housing"],
    ["eurovoc-2026", "Agriculture"],
    ["fast-topical-2026", "Railroads"],
    ["lcsh-subjects-2026", "Bridges"],
    ["gemet-2026", "Ozone"],
    ["gcmd-2026", "Glaciers"],
    ["nasa-thesaurus-2026", "Propulsion"],
    ["doe-osti-2026", "Reactors"],
    ["ndl-2026", "コーヒー"],
  ]) {
    const out = Links.buildOutboundLinks({
      id: `urn:ref:${release}:1`,
      label,
      release,
      ring: "subject",
    });
    assert.equal(out.spicyGov.href, `https://spicygov.ai/#/search?q=${encodeURIComponent(label)}`);
    assert.doesNotMatch(out.spicyGov.href, /#\/topic\//);
  }

  // Non-agency entity / value rings stay OFF #/topic/<slug>.
  for (const [release, ring, label] of [
    ["courtlistener-jurisdictions-2026", "entity", "Supreme Court"],
    ["naics-2022", "value", "Software Publishers"],
    ["psc-2026", "value", "IT Support"],
    ["opm-ehri-workforce-codes-2026", "value", "General Schedule"],
  ]) {
    const out = Links.buildOutboundLinks({
      id: `urn:ref:${release}:1`,
      label,
      release,
      ring,
    });
    assert.notEqual(out.kind, "concept");
    assert.equal(out.spicyGov.href, `https://spicygov.ai/#/search?q=${encodeURIComponent(label)}`);
    assert.doesNotMatch(out.spicyGov.href, /#\/topic\//);
  }

  // All 6 real RefSpec agency URN prefixes classify as agency even under ring: "entity".
  const frAgency = Links.buildOutboundLinks({
    id: "urn:ref:federal-register-agency:environmental-protection-agency",
    sourceCode: "EPA",
    label: "Environmental Protection Agency",
    ring: "entity",
  });
  assert.equal(frAgency.kind, "agency");
  assert.equal(
    frAgency.spicyGov.href,
    "https://spicygov.ai/#/entity/federal-agency/" +
      encodeURIComponent("urn:ref:federal-register-agency:environmental-protection-agency")
  );
  assert.equal(frAgency.spicyRegs.href, "https://app.spicy-regs.dev/feed?agency=EPA");

  const regsAgency = Links.buildOutboundLinks({
    id: "urn:ref:regulations-gov-agency:epa",
    label: "Environmental Protection Agency",
    ring: "entity",
  });
  assert.equal(regsAgency.kind, "agency");
  assert.equal(regsAgency.spicyGov.href, "https://spicygov.ai/#/entity/federal-agency/EPA");
  assert.equal(regsAgency.spicyRegs.href, "https://app.spicy-regs.dev/feed?agency=EPA");

  for (const [id, label] of [
    ["urn:ref:ecfr-agency:environmental-protection-agency", "Environmental Protection Agency"],
    ["urn:ref:federal-hierarchy-org:100004455", "Department of Energy"],
    ["urn:ref:fcc-organizational-unit:wireless-bureau", "Wireless Bureau"],
    ["urn:ref:opm-ehri-agency-subelement:EP00", "EPA Sub-office"],
  ]) {
    const out = Links.buildOutboundLinks({ id, label, ring: "entity" });
    assert.equal(out.kind, "agency", `${id} should classify as agency`);
    assert.equal(out.spicyGov.href, `https://spicygov.ai/#/search?q=${encodeURIComponent(label)}`);
    assert.equal(out.spicyRegs.href, `https://app.spicy-regs.dev/search?q=${encodeURIComponent(label)}`);
  }

  const agencyCodeOnly = Links.buildOutboundLinks({
    kind: "agency",
    id: "org:example-epa",
    sourceCode: "epa",
    label: "Environmental Protection Agency",
  });
  assert.equal(agencyCodeOnly.spicyGov.href, "https://spicygov.ai/#/entity/federal-agency/EPA");
  assert.equal(agencyCodeOnly.spicyRegs.href, "https://app.spicy-regs.dev/feed?agency=EPA");

  const act = Links.buildOutboundLinks({
    id: "urn:ref:usc-popular-names:clean-water-act",
    label: "Clean Water Act",
    release: "usc-popular-names-2026",
    ring: "statute",
  });
  assert.equal(act.kind, "popular-act");
  assert.equal(act.spicyGov.href, "https://spicygov.ai/#/entity/popular-act/Clean%20Water%20Act");
  assert.equal(act.spicyRegs.href, "https://app.spicy-regs.dev/search?q=Clean%20Water%20Act");

  // Scheme boundary check when opaque release/id values follow space-joined entry.scheme.
  const schemeTopic = Links.buildOutboundLinks({
    scheme: "urn:ref:atlas-resource-scheme:crs-policy-areas",
    releaseIdentifier: "rel-opaque",
    release: "urn:ref:atlas-release:3:opaque:1",
    id: "urn:ref:opaque:001",
    label: "Health",
    ring: "subject",
  });
  assert.equal(schemeTopic.kind, "concept");
  assert.equal(schemeTopic.spicyGov.href, "https://spicygov.ai/#/topic/health");

  const schemeNaics = Links.buildOutboundLinks({
    scheme: "urn:ref:atlas-resource-scheme:naics",
    releaseIdentifier: "rel-opaque",
    release: "urn:ref:atlas-release:3:opaque:2",
    id: "urn:ref:opaque:002",
    label: "Software Publishers",
    ring: "subject",
  });
  assert.equal(schemeNaics.kind, "value");
  assert.equal(schemeNaics.spicyGov.href, "https://spicygov.ai/#/search?q=Software%20Publishers");
  assert.doesNotMatch(schemeNaics.spicyGov.href, /#\/topic\//);

  // SEMANTIC_RINGS plain-English labels.
  assert.equal(Links.plainKindLabel("subject"), "Policy topic");
  assert.equal(Links.plainKindLabel("entity"), "Organization / entity");
  assert.equal(Links.plainKindLabel("value"), "Code / value");
  assert.equal(Links.plainKindLabel("legalIdentity"), "Legal identity");
});

test("reference-links.js enforces Silence = Healthy Default, plain-English labels, and safe URLs", () => {
  assert.deepEqual(Links.exceptionBadges({ status: "active" }), []);
  assert.deepEqual(Links.exceptionBadges({ status: "deprecated", unresolved: true, inferred: true }), [
    "Deprecated",
    "Unresolved",
  ]);
  assert.equal(Links.plainRelationType("NativeRelationAssertion"), "Published relationship");
  assert.equal(Links.plainRelationType("CrossRingRelationAssertion"), "Cross-kind link");
  assert.equal(Links.plainRelationType("DerivedRelation"), "Inferred link");
  assert.equal(Links.safeHttpUrl("javascript:alert(1)"), "");
  assert.equal(Links.safeHttpUrl("data:text/html,hi"), "");
  assert.equal(Links.safeHttpUrl("https://www.federalregister.gov/d/123"), "https://www.federalregister.gov/d/123");
});

test("both map pages use the same motion policy for canvas and scrolling", () => {
  for (const name of ["index.html", "release.html"]) {
    const html = readPublic(name);
    assert.match(html, /src="\/assets\/graph\.js"/);
    assert.doesNotMatch(html, /requestAnimationFrame|behavior:\s*["']smooth/);
  }
  const css = readPublic("assets/reference-dictionary.css");
  const reduced = css.match(/@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([^}]+)/)?.[1];
  assert.match(reduced, /transition:\s*none/);
  assert.match(reduced, /animation:\s*none/);
});

test("reduced motion finishes layout and camera movement without scheduling a frame", () => {
  const media = { matches: true };
  const frames = new Map();
  let id = 0;
  const window = {};
  vm.runInNewContext(readPublic("assets/graph.js"), {
    window,
    matchMedia(query) {
      assert.equal(query, "(prefers-reduced-motion: reduce)");
      return media;
    },
    performance: { now: () => 0 },
    requestAnimationFrame(callback) { frames.set(++id, callback); return id; },
    cancelAnimationFrame(key) { frames.delete(key); },
  });
  const graph = window.RefSpecGraph;
  const map = { view: { x: 10, y: 20, k: 1 } };
  const target = { x: 20, y: 40, k: 2 };
  const updates = [];
  const scroll = [];
  const element = { scrollIntoView: options => scroll.push(options.behavior) };
  graph.animate(280, value => updates.push(value));
  graph.move(map, target, () => updates.push(map.view.k), 220);
  graph.reveal(element);
  assert.deepEqual(updates, [1, 2]);
  assert.deepEqual({ ...map.view }, target);
  assert.equal(id, 0);

  // Positive motion is the control. A replacement animation cancels the old
  // one, and switching the preference mid-frame must finish the new one.
  media.matches = false;
  graph.reveal(element);
  assert.deepEqual(scroll, ["instant", "smooth"]);
  graph.move(map, { ...target, k: 3 }, () => assert.fail("superseded frame"), 200);
  graph.move(map, { ...target, k: 4 }, () => updates.push(map.view.k), 200);
  function step(now) {
    assert.equal(frames.size, 1);
    const [[key, callback]] = frames;
    frames.delete(key);
    callback(now);
  }
  step(100);
  assert.ok(map.view.k > 2 && map.view.k < 4);
  media.matches = true;
  step(110);
  assert.equal(updates.at(-1), 4);
  assert.equal(frames.size, 0);
});
