/**
 * Shared plain-English labeling and verified cross-site outbound links for
 * the RefSpec Reference Dictionary (browser global `window.RefSpecLinks` and
 * Node CommonJS export for unit tests).
 *
 * Route conventions verified against SpicyGov (`docs/IA_STANDARD.md` §0,
 * `src/utils/topicSlug.ts`, `src/server/dossiers/linkValidator.ts`) and
 * SpicyRegs (`https://app.spicy-regs.dev/{feed?agency=...,search?q=...}`).
 */
(function (root) {
  "use strict";

  const SPICYGOV_ORIGIN = "https://spicygov.ai";
  const SPICYREGS_ORIGIN = "https://app.spicy-regs.dev";
  const AGENCY_CODE_RE = /^[A-Z][A-Z0-9_-]{1,15}$/;
  const FR_AGENCY_IRI_PREFIX = "urn:ref:federal-register-agency:";
  const REGS_GOV_AGENCY_IRI_PREFIX = "urn:ref:regulations-gov-agency:";
  const AGENCY_IRI_PREFIXES = [
    FR_AGENCY_IRI_PREFIX,
    "urn:ref:ecfr-agency:",
    "urn:ref:federal-hierarchy-org:",
    REGS_GOV_AGENCY_IRI_PREFIX,
    "urn:ref:fcc-organizational-unit:",
    "urn:ref:opm-ehri-agency-subelement:",
  ];
  const AGENCY_SOURCE_TOKENS = [
    "federal-register-agency",
    "ecfr-agency",
    "federal-hierarchy-org",
    "regulations-gov-agency",
    "fcc-organizational-unit",
    "opm-ehri-agency-subelement",
    "gov-unit",
  ];
  /** Matches SpicyGov's EXCLUDED_NON_SCHEME_POLICY_AREAS (`src/utils/topicSlug.ts`). */
  const EXCLUDED_NON_SCHEME_POLICY_AREAS = new Set([
    "commemorations",
    "private legislation",
  ]);
  /** Official U.S. policy/subject schemes backed by SpicyGov `#/topic/<slug>` pages. */
  const SPICYGOV_TOPIC_SCHEME_TOKENS = [
    "crs-policy-areas",
    "crs-legislative-subject-terms",
    "federal-register-api-topics",
    "federal-register-thesaurus-2025",
    "federal-register-thesaurus:2025",
    "gao-topics",
    "lda-general-issue-codes",
  ];
  const NON_TOPIC_VALUE_TOKENS = [
    "courtlistener-jurisdictions",
    "naics",
    "psc",
    "opm-ehri-workforce-codes",
  ];

  const RELATION_SOURCE_LABELS = {
    NativeRelationAssertion: "Published relationship",
    MappingAssertion: "Cross-list match",
    CrossRingRelationAssertion: "Cross-kind link",
    SourceAssignment: "Source assignment",
    DerivedRelation: "Inferred link",
  };

  const RELATION_SOURCE_EXPLANATIONS = {
    NativeRelationAssertion: "Published directly by the source list.",
    MappingAssertion: "Supplied as a match between two separate official lists.",
    CrossRingRelationAssertion: "Connects two different kinds of official records.",
    SourceAssignment: "Recorded by the source document or catalog.",
    DerivedRelation: "Inferred automatically by a documented rule; not asserted directly by a publisher.",
  };

  function shortSegment(value) {
    return String(value ?? "").split(/[#/:]/).filter(Boolean).pop() || String(value ?? "");
  }

  function humanize(value) {
    return String(value ?? "")
      .replace(/([a-z])([A-Z])/g, "$1 $2")
      .replace(/[-_]/g, " ")
      .replace(/^./, function (char) {
        return char.toUpperCase();
      });
  }

  /** Matches SpicyGov's `toPolicyAreaSlug()` character-for-character. */
  function toTopicSlug(label) {
    return String(label ?? "")
      .trim()
      .toLowerCase()
      .replace(/&/g, "and")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
  }

  function isExcludedPolicyAreaLabel(label) {
    return EXCLUDED_NON_SCHEME_POLICY_AREAS.has(String(label ?? "").trim().toLowerCase());
  }

  function hasSchemeToken(haystack, token) {
    const escaped = token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`(?:^|[\\s:/_-])${escaped}(?:$|[\\s:/_-])`).test(haystack);
  }

  function entrySourceHaystack(entry) {
    return [entry?.scheme, entry?.releaseIdentifier, entry?.release, entry?.id]
      .filter(Boolean)
      .map(function (value) {
        return String(value).toLowerCase();
      })
      .join(" ");
  }

  function extractAgencyCode(entry) {
    const explicit = String(entry?.sourceCode ?? "").trim().toUpperCase();
    if (AGENCY_CODE_RE.test(explicit)) return explicit;
    const id = String(entry?.id ?? "").trim();
    if (id.toLowerCase().startsWith(REGS_GOV_AGENCY_IRI_PREFIX)) {
      let suffix = id.slice(REGS_GOV_AGENCY_IRI_PREFIX.length);
      try {
        suffix = decodeURIComponent(suffix);
      } catch {
        // Keep raw suffix if percent-encoding is malformed.
      }
      const candidate = suffix.trim().toUpperCase();
      if (AGENCY_CODE_RE.test(candidate)) return candidate;
    }
    return "";
  }

  function isSpicyGovTopicScheme(entry) {
    const haystack = entrySourceHaystack(entry);
    if (!haystack) return false;
    return SPICYGOV_TOPIC_SCHEME_TOKENS.some(function (token) {
      return hasSchemeToken(haystack, token);
    });
  }

  function safeHttpUrl(value) {
    const raw = String(value ?? "").trim();
    if (!raw) return "";
    try {
      const parsed = new URL(raw);
      return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "";
    } catch {
      return "";
    }
  }

  function plainRelationType(statementType) {
    return RELATION_SOURCE_LABELS[statementType] || "Published relationship";
  }

  function plainRelationExplanation(statementType) {
    return RELATION_SOURCE_EXPLANATIONS[statementType] || "Preserved from the source record.";
  }

  function plainKindLabel(ring) {
    const normalized = String(ring ?? "").trim().toLowerCase();
    if (!normalized) return "Official entry";
    if (normalized === "legalidentity" || normalized === "legal-identity") {
      return "Legal identity";
    }
    if (normalized === "value") {
      return "Code / value";
    }
    if (normalized === "entity") {
      return "Organization / entity";
    }
    if (normalized.includes("concept") || normalized.includes("subject") || normalized.includes("topic")) {
      return "Policy topic";
    }
    if (normalized.includes("agency") || normalized.includes("org")) {
      return "Organization / agency";
    }
    if (normalized.includes("law") || normalized.includes("statute") || normalized.includes("act")) {
      return "Law / statute";
    }
    if (normalized.includes("classification") || normalized.includes("code")) {
      return "Classification code";
    }
    return humanize(ring);
  }

  function plainSourceName(value, releaseNames) {
    const raw = (releaseNames && typeof releaseNames.get === "function" && releaseNames.get(value)) || shortSegment(value);
    const aliases = [
      [/^elsst-/, "ELSST"],
      [/^eurovoc-domains-/, "EuroVoc domains"],
      [/^eurovoc-/, "EuroVoc"],
      [/^fast-/, "FAST"],
      [/^mesh-/, "MeSH"],
      [/^lcsh-/, "Library of Congress Subjects"],
      [/^opm-ehri-/, "OPM data standards"],
      [/^federal-register-api-topics-/, "Federal Register topics"],
      [/^federal-register-thesaurus-/, "Federal Register thesaurus"],
      [/^federal-register-agency/, "Federal Register agencies"],
      [/^crs-policy-areas/, "CRS policy areas"],
      [/^crs-legislative-subject-terms/, "CRS subject terms"],
      [/^usc-popular-names/, "U.S. Code popular names"],
    ];
    for (const [pattern, label] of aliases) {
      if (pattern.test(raw)) return label;
    }
    return humanize(String(raw).replace(/-20\d\d(?:-\d\d-\d\d)?$/, ""));
  }

  function classifyEntry(entry) {
    if (
      entry?.kind === "agency" ||
      entry?.kind === "popular-act" ||
      entry?.kind === "concept" ||
      entry?.kind === "entity" ||
      entry?.kind === "value"
    ) {
      return entry.kind;
    }
    const id = String(entry?.id ?? "").toLowerCase();
    const ring = String(entry?.ring ?? "").trim().toLowerCase();
    const haystack = entrySourceHaystack(entry);

    if (
      AGENCY_IRI_PREFIXES.some(function (prefix) {
        return id.startsWith(prefix);
      }) ||
      extractAgencyCode(entry) ||
      AGENCY_SOURCE_TOKENS.some(function (token) {
        return hasSchemeToken(haystack, token);
      }) ||
      ring.includes("agency") ||
      ring.includes("organization") ||
      ring === "org" ||
      id.includes(":agency:")
    ) {
      return "agency";
    }

    if (
      haystack.includes("popular-name") ||
      haystack.includes("popular-act") ||
      haystack.includes("public-law") ||
      hasSchemeToken(haystack, "usc") ||
      haystack.includes("usc-popular-names") ||
      ring.includes("statute") ||
      ring.includes("law") ||
      ring.includes("legislation")
    ) {
      return "popular-act";
    }

    if (
      ring === "value" ||
      NON_TOPIC_VALUE_TOKENS.some(function (token) {
        return hasSchemeToken(haystack, token);
      })
    ) {
      return "value";
    }

    if (ring === "entity" || ring === "legalidentity" || ring === "legal-identity") {
      return "entity";
    }

    return "concept";
  }

  function extractLabel(entry) {
    if (typeof entry?.label === "string" && entry.label.trim()) return entry.label.trim();
    const preferred = Array.isArray(entry?.labels)
      ? entry.labels.find(function (row) {
          return row && row.role === "preferred" && row.value;
        }) || entry.labels[0]
      : null;
    if (preferred && typeof preferred.value === "string" && preferred.value.trim()) {
      return preferred.value.trim();
    }
    return shortSegment(entry?.id ?? "");
  }

  /**
   * Builds canonical outbound links to SpicyGov and SpicyRegs.
   *
   * - U.S. policy/subject concepts in SpicyGov's backed topic schemes route to
   *   `https://spicygov.ai/#/topic/<slug>` (never legacy `#/entity/atlas-concept/...`,
   *   and never excluded non-scheme labels like "Commemorations" or "Private Legislation").
   *   International/external vocabularies and `entity`/`value` lists route to
   *   `https://spicygov.ai/#/search?q=<label>`.
   * - Agencies route to `https://spicygov.ai/#/entity/federal-agency/<key>`
   *   when backed by a canonical Federal Register agency IRI or valid agency code
   *   (otherwise `#/search?q=...`), plus `https://app.spicy-regs.dev/feed?agency=<code>`
   *   when a valid agency code is available (otherwise `/search?q=...`).
   * - Popular acts route to `https://spicygov.ai/#/entity/popular-act/<label>`
   *   plus `https://app.spicy-regs.dev/search?q=<label>`.
   */
  function buildOutboundLinks(entry) {
    const label = extractLabel(entry);
    const id = String(entry?.id ?? "").trim();
    const sourceCode = extractAgencyCode(entry);
    const kind = classifyEntry(entry);
    const encodedLabel = encodeURIComponent(label);

    let spicyGovUrl;
    let spicyRegsUrl;

    if (kind === "agency") {
      if (id.toLowerCase().startsWith(FR_AGENCY_IRI_PREFIX)) {
        spicyGovUrl = `${SPICYGOV_ORIGIN}/#/entity/federal-agency/${encodeURIComponent(id)}`;
      } else if (sourceCode) {
        spicyGovUrl = `${SPICYGOV_ORIGIN}/#/entity/federal-agency/${encodeURIComponent(sourceCode)}`;
      } else {
        spicyGovUrl = `${SPICYGOV_ORIGIN}/#/search?q=${encodedLabel}`;
      }
      spicyRegsUrl = sourceCode
        ? `${SPICYREGS_ORIGIN}/feed?agency=${encodeURIComponent(sourceCode)}`
        : `${SPICYREGS_ORIGIN}/search?q=${encodedLabel}`;
    } else if (kind === "popular-act") {
      spicyGovUrl = `${SPICYGOV_ORIGIN}/#/entity/popular-act/${encodedLabel}`;
      spicyRegsUrl = `${SPICYREGS_ORIGIN}/search?q=${encodedLabel}`;
    } else if (kind === "concept" && isSpicyGovTopicScheme(entry) && !isExcludedPolicyAreaLabel(label)) {
      const slug = toTopicSlug(label);
      spicyGovUrl = slug
        ? `${SPICYGOV_ORIGIN}/#/topic/${encodeURIComponent(slug)}`
        : `${SPICYGOV_ORIGIN}/#/search?q=${encodedLabel}`;
      spicyRegsUrl = `${SPICYREGS_ORIGIN}/search?q=${encodedLabel}`;
    } else {
      spicyGovUrl = `${SPICYGOV_ORIGIN}/#/search?q=${encodedLabel}`;
      spicyRegsUrl = `${SPICYREGS_ORIGIN}/search?q=${encodedLabel}`;
    }

    return {
      kind,
      spicyGov: {
        label: "See live bills, rules & audits on SpicyGov →",
        href: spicyGovUrl,
        host: "spicygov.ai",
      },
      spicyRegs: {
        label: "See open dockets on SpicyRegs →",
        href: spicyRegsUrl,
        host: "app.spicy-regs.dev",
      },
    };
  }

  /**
   * Silence = Healthy Default: return at most 2 exception badges, and zero
   * badges for healthy/active entries (no "Up to date" / "Active" noise).
   */
  function exceptionBadges(item) {
    const badges = [];
    const status = String(item?.status ?? "").toLowerCase();
    if (status.includes("deprecated")) {
      badges.push("Deprecated");
    }
    if (item?.unresolved) {
      badges.push("Unresolved");
    }
    if (item?.statement_type === "DerivedRelation" || item?.inferred) {
      badges.push("Inferred link");
    }
    return badges.slice(0, 2);
  }

  const api = {
    SPICYGOV_ORIGIN,
    SPICYREGS_ORIGIN,
    toTopicSlug,
    isExcludedPolicyAreaLabel,
    isSpicyGovTopicScheme,
    safeHttpUrl,
    plainRelationType,
    plainRelationExplanation,
    plainKindLabel,
    plainSourceName,
    classifyEntry,
    buildOutboundLinks,
    exceptionBadges,
  };

  root.RefSpecLinks = api;
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window);
