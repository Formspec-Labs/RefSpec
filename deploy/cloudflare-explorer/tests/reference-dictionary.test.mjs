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
    const visibleDefault = stripScriptsAndStyles(html);
    assert.doesNotMatch(visibleDefault, /NativeRelationAssertion/);
    assert.doesNotMatch(visibleDefault, /CrossRingRelationAssertion/);
    assert.doesNotMatch(visibleDefault, /REF-038/);
  }
  const agencies = readPublic("agencies.html");
  assert.match(agencies, /data-label="Code"/);
  assert.match(agencies, /data-label="Agency &amp; links"/);
  assert.match(agencies, /\/api\/agency-projection\?q=/);
});

test("inline scripts and shared JS files have valid syntax", () => {
  for (const page of HTML_PAGES) {
    const scripts = extractInlineScripts(readPublic(page));
    assert.ok(scripts.length >= 1, `${page} must include inline controller script`);
    for (const [idx, code] of scripts.entries()) {
      assert.doesNotThrow(() => new vm.Script(code, { filename: `${page}#script-${idx}` }));
    }
  }
  for (const asset of ["assets/reference-links.js", "assets/data-layer.js"]) {
    assert.doesNotThrow(() => new vm.Script(readPublic(asset), { filename: asset }));
  }
});

test("reference-links.js routes concepts, agencies, and popular acts to canonical sister-site URLs", () => {
  assert.equal(Links.toTopicSlug("Health & Human Services"), "health-and-human-services");
  assert.equal(Links.toTopicSlug("  Science, Technology, Communications! "), "science-technology-communications");

  const concept = Links.buildOutboundLinks({
    id: "urn:ref:crs-policy-areas:health",
    label: "Health",
    release: "crs-policy-areas-2026",
    ring: "concept",
  });
  assert.equal(concept.kind, "concept");
  assert.equal(concept.spicyGov.href, "https://spicygov.ai/#/topic/health");
  assert.equal(concept.spicyGov.label, "See live bills, rules & audits on SpicyGov →");
  assert.equal(concept.spicyRegs.href, "https://app.spicy-regs.dev/search?q=Health");
  assert.equal(concept.spicyRegs.label, "See open dockets on SpicyRegs →");
  assert.doesNotMatch(concept.spicyGov.href, /atlas-concept/);

  const nonLatin = Links.buildOutboundLinks({
    id: "urn:ref:ndl:coffee",
    label: "コーヒー",
    release: "ndl-2026",
    ring: "concept",
  });
  assert.equal(nonLatin.spicyGov.href, "https://spicygov.ai/#/search?q=" + encodeURIComponent("コーヒー"));
  assert.doesNotMatch(nonLatin.spicyGov.href, /#\/topic\/$/);

  const agency = Links.buildOutboundLinks({
    kind: "agency",
    id: "urn:ref:federal-register-agency:environmental-protection-agency",
    sourceCode: "EPA",
    label: "Environmental Protection Agency",
  });
  assert.equal(
    agency.spicyGov.href,
    "https://spicygov.ai/#/entity/federal-agency/" +
      encodeURIComponent("urn:ref:federal-register-agency:environmental-protection-agency")
  );
  assert.equal(agency.spicyRegs.href, "https://app.spicy-regs.dev/feed?agency=EPA");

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
