/**
 * Optional live `ddk-search-graph-v2` client for RefSpec Explorer.
 *
 * Calls `POST /api/search`, `POST /api/resolve`, and `POST /api/graph` on
 * `https://ddk.spicygov.ai` for the `refspec` catalog and returns `null` on any
 * timeout, offline error, redirect, oversized payload, or invalid response so
 * callers fall back instantly to the bundled ~330 KB gzip static search and ties graph.
 */

import agencies from '../agencies.ts';
import { tokens } from './text.ts';

const FR = 'urn:ref:federal-register-agency:';
const agencyNumbers = new Map(Object.entries(agencies).map(([id, slug]) => [slug, id]));

export const DDK_LIVE_BASE_URL = 'https://ddk.spicygov.ai';
export const DDK_REFSPEC_CATALOG_ID = 'refspec';
export const DEFAULT_DDK_LIVE_TIMEOUT_MS = 2_000;
const MAX_LIVE_RESPONSE_BYTES = 1 * 1024 * 1024;
const ALLOWED_LIVE_HOSTS: ReadonlySet<string> = new Set(['ddk.spicygov.ai']);

/** Explorer slug -> canonical DDK `refspec` dataset name (`deploy/ddk/catalog.py`). */
export const SLUG_TO_DDK_DATASET: Readonly<Record<string, string>> = {
  agency: 'agency-registry-organizations',
  regsgov: 'agency-projection',
  law: 'laws',
  usc: 'usc-section-names',
  cfr: 'cfr-parts',
  eo: 'executive-orders',
  'omb-form': 'omb-control-numbers',
  'ecfr-agency': 'ecfr-agencies',
  county: 'county-succession',
  'us-county': 'us-counties',
  'us-state': 'us-states',
  court: 'courtlistener-courts',
  id: 'identifier-definitions',
  naics: 'naics',
  psc: 'psc',
  fec: 'fec-codes',
  'usc-title': 'usc-titles',
};

const SCHEME = 'urn:ref:atlas-resource-scheme:';
/** The civic schemes in Explorer's data/lists.tsv that share the Atlas concepts table. */
export const ATLAS_CONCEPT_SLUG_TO_SCHEME: Readonly<Record<string, string>> = {
  'sam-org': SCHEME + 'federal-hierarchy',
  'opm-agency': SCHEME + 'opm-ehri-workforce-codes:agency-subelement',
  court: SCHEME + 'courtlistener-jurisdictions',
  'bill-status': SCHEME + 'congress-billstatus-native-controls',
  'cfr-title': SCHEME + 'ecfr-cfr-structure',
  'unified-agenda': SCHEME + 'unified-agenda-native-controls',
  'agenda-authority': SCHEME + 'unified-agenda-legal-authority-citations',
  'cra-form': SCHEME + 'gao-cra-submission-form-controls',
  'fr-thesaurus': SCHEME + 'federal-register-thesaurus-2025',
  'fr-topic': SCHEME + 'federal-register-api-topics',
  'crs-subject': SCHEME + 'crs-legislative-subject-terms',
  'policy-area': SCHEME + 'crs-policy-areas',
  'gao-topic': SCHEME + 'gao-topics',
  'award-type': SCHEME + 'usaspending-award-type-codes',
  assistance: SCHEME + 'sam-assistance-listing-controls',
  'spending-field': SCHEME + 'governmentwide-spending-data-model',
  'spending-code': SCHEME + 'governmentwide-spending-data-model:domain-values',
  'budget-code': SCHEME + 'omb-a11-budget-codes',
  'treasury-account': SCHEME + 'treasury-account-symbol-structure',
  'fund-group': SCHEME + 'treasury-fast-book:fund-groups',
  'lobby-issue': SCHEME + 'lda-general-issue-codes',
  'lobby-filing': SCHEME + 'lda-filing-types',
  'nature-of-suit': SCHEME + 'nature-of-suit',
  'oversight-report': SCHEME + 'oversight-report-types',
  govinfo: SCHEME + 'govinfo-collections',
  ferc: SCHEME + 'ferc-elibrary-native-controls',
  'ferc-docket': SCHEME + 'ferc-elibrary-identifiers',
};
export const SCHEME_TO_ATLAS_SLUG: ReadonlyMap<string, string> = new Map(
  Object.entries(ATLAS_CONCEPT_SLUG_TO_SCHEME).map(([slug, scheme]) => [scheme, slug]),
);

export function ddkTargetForSlug(slug: string): { dataset: string; scheme?: string } | null {
  if (Object.hasOwn(SLUG_TO_DDK_DATASET, slug)) return { dataset: SLUG_TO_DDK_DATASET[slug] };
  return Object.hasOwn(ATLAS_CONCEPT_SLUG_TO_SCHEME, slug)
    ? { dataset: 'atlas-concepts', scheme: ATLAS_CONCEPT_SLUG_TO_SCHEME[slug] }
    : null;
}

export interface DdkLiveConfig {
  baseUrl?: string;
  catalogId?: string;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
  signal?: AbortSignal;
  enabled?: boolean;
}

export interface LiveSearchHit {
  key: string;
  label: string;
  code: string | null;
  listSlug: string;
  snippet: string;
  source: 'ddk-search-graph-v2';
}

export interface LiveResolveMatch {
  dataset: string;
  matchedKey: string[];
  keyKind: string;
  recordStatus: string | null;
  successorKey: string[] | null;
  payload: Record<string, unknown>;
}

export interface LiveGraphNeighbor {
  key: string;
  name: string;
  edgeId: string;
  direction: 'in' | 'out';
  external: boolean;
  externalCatalog?: string;
}

let activeConfig: Required<Omit<DdkLiveConfig, 'fetchImpl' | 'signal'>> & { fetchImpl?: typeof fetch } = {
  baseUrl: DDK_LIVE_BASE_URL,
  catalogId: DDK_REFSPEC_CATALOG_ID,
  timeoutMs: DEFAULT_DDK_LIVE_TIMEOUT_MS,
  enabled: true,
};

export function configureDdkLive(config: DdkLiveConfig): void {
  activeConfig = {
    baseUrl: (config.baseUrl ?? DDK_LIVE_BASE_URL).replace(/\/+$/, ''),
    catalogId: config.catalogId ?? DDK_REFSPEC_CATALOG_ID,
    timeoutMs: config.timeoutMs ?? DEFAULT_DDK_LIVE_TIMEOUT_MS,
    enabled: config.enabled ?? true,
    fetchImpl: config.fetchImpl,
  };
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value);

function isAllowedEndpoint(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.username || parsed.password) return false;
    if (
      parsed.protocol === 'http:' &&
      (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost')
    ) {
      return true;
    }
    return parsed.protocol === 'https:' && ALLOWED_LIVE_HOSTS.has(parsed.hostname);
  } catch {
    return false;
  }
}

async function readBoundedJson(response: Response, maxBytes: number): Promise<unknown | null> {
  if (!response.body) {
    const ab = await response.arrayBuffer();
    if (ab.byteLength > maxBytes) return null;
    return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(ab)) as unknown;
  }
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel();
        return null;
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const joined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    joined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(joined)) as unknown;
}

async function postLiveJson(path: string, body: Record<string, unknown>, config?: DdkLiveConfig): Promise<unknown | null> {
  const enabled = config?.enabled ?? activeConfig.enabled;
  if (!enabled || config?.signal?.aborted) return null;
  const baseUrl = (config?.baseUrl ?? activeConfig.baseUrl).replace(/\/+$/, '');
  const endpoint = `${baseUrl}${path}`;
  if (!isAllowedEndpoint(endpoint)) return null;
  const timeoutMs = config?.timeoutMs ?? activeConfig.timeoutMs;
  const fetchFn = config?.fetchImpl ?? activeConfig.fetchImpl ?? globalThis.fetch;
  if (typeof fetchFn !== 'function') return null;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const onOuterAbort = () => controller.abort(config?.signal?.reason);
  config?.signal?.addEventListener('abort', onOuterAbort, { once: true });

  try {
    const response = await fetchFn(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
      redirect: 'error',
      signal: controller.signal,
    });
    if (response.redirected || !response.ok) return null;
    return await readBoundedJson(response, MAX_LIVE_RESPONSE_BYTES);
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
    config?.signal?.removeEventListener('abort', onOuterAbort);
  }
}

const cleanPart = (value: unknown): string =>
  typeof value === 'string' || typeof value === 'number' ? String(value).trim() : '';

const FEC_KIND = new Map([
  ['fec-committee-designation', 'committeeDesignation'],
  ['fec-committee-type', 'committeeType'],
  ['fec-filing-frequency', 'filingFrequency'],
  ['fec-organization-type', 'organizationType'],
  ['fec-party', 'party'],
]);
const FEC_PREFIX = new Map([...FEC_KIND].map(([prefix, kind]) => [kind, prefix]));
const SIMPLE_KEYS = new Map([
  ['ecfr-agencies', ['ecfr-agency', 'ecfr_agency']],
  ['county-succession', ['county', 'county_fips']],
  ['us-counties', ['us-county', 'county_fips']],
  ['us-states', ['us-state', 'state_fips']],
  ['identifier-definitions', ['id', 'name']],
  ['naics', ['naics', 'code']],
  ['psc', ['psc', 'code']],
  ['usc-titles', ['usc-title', 'title']],
]);
const NATIVE_ATLAS_PREFIX = new Map([
  ['sam-org', 'urn:ref:federal-hierarchy-org:'],
  ['opm-agency', 'urn:ref:opm-ehri-agency-subelement:'],
  ['gao-topic', 'urn:ref:gao-topic:'],
  ['spending-field', 'urn:ref:gsdm:data-element:'],
  ['spending-code', 'urn:ref:gsdm:domain-value:'],
  ['treasury-account', 'urn:ref:treasury-account:'],
  ['fund-group', 'urn:ref:treasury-fast-book:fund-group:'],
]);
const NO_CODE_ATLAS = new Map([
  ['fr-topic', 'federal-register-api'],
  ['fr-thesaurus', 'federal-register-thesaurus'],
  ['crs-subject', 'loc-lst'],
  ['policy-area', 'loc-cgpa'],
]);
const CODED_ATLAS_TOKENS = new Map([
  ['court', /^courtlistener$/],
  ['bill-status', /^billstatus-/],
  ['cfr-title', /^ecfr-cfr-titles$/],
  ['unified-agenda', /^unified-agenda-(?!legal-authority$)/],
  ['agenda-authority', /^unified-agenda-legal-authority$/],
  ['cra-form', /^gao-cra-/],
  ['award-type', /^usaspending-award-types$/],
  ['assistance', /^sam-assistance-/],
  ['budget-code', /^omb-a11-/],
  ['lobby-issue', /^lda-general-issues$/],
  ['lobby-filing', /^lda-filing-types$/],
  ['nature-of-suit', /^uscourts-nature-of-suit$/],
  ['oversight-report', /^oversight-report-types$/],
  ['govinfo', /^govinfo-collections$/],
  ['ferc', /^ferc-(?:document-class-types|sectors|security-levels)$/],
  ['ferc-docket', /^ferc-docket-prefixes$/],
]);
const SPLIT_ATLAS = new Set(['bill-status', 'cra-form', 'assistance', 'budget-code', 'ferc']);
const SOURCE_CONCEPT = /^urn:ref:source-concept:v2:([a-z0-9-]+):([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$/;
const INVALID_LOCAL = /[\s\p{Cc}\p{Cs}]/u;
const COURT_ID = /^[A-Za-z0-9][A-Za-z0-9-]{0,31}$/;
// Explorer keeps the Florida circuit courts' ordinal addresses from the Atlas notations.
const COURT_IDS_BY_LOCAL = new Map<string, string>([
  ['txctapp13a', 'txctapp13A'],
  ['txctapp13b', 'txctapp13B'],
  ...Array.from({ length: 20 }, (_, index): [string, string] => {
    const ordinal = index + 1;
    return [`${ordinal}${['st', 'nd', 'rd'][index] ?? 'th'}`, `flacirct${ordinal}`];
  }),
]);
const COURT_LOCALS_BY_ID = new Map([...COURT_IDS_BY_LOCAL].map(([local, id]) => [id, local]));

function localPart(value: string, spending = false): string | null {
  if (!value || INVALID_LOCAL.test(value)) return null;
  // Spending terms can include quoted punctuation, including slashes in the local ID.
  return spending || (!/[/\\?#]/.test(value) && value !== '.' && value !== '..') ? value : null;
}

function atlasLocal(slug: string, resource: string, notation?: unknown, sourceRelease?: unknown): string | null {
  const prefix = NATIVE_ATLAS_PREFIX.get(slug);
  if (prefix) {
    if (!resource.startsWith(prefix)) return null;
    let tail = resource.slice(prefix.length);
    if (slug === 'spending-code') tail = tail.replace(':default:', ':').replaceAll(':', '.');
    else if (tail.includes(':')) return null;
    try {
      const local = decodeURIComponent(tail).replaceAll(' ', '_');
      return localPart(local, slug.startsWith('spending-'));
    } catch {
      return null;
    }
  }
  const concept = SOURCE_CONCEPT.exec(resource);
  if (!concept) return null;
  const [, token, id] = concept;
  const uncoded = NO_CODE_ATLAS.get(slug);
  if (uncoded) return token === uncoded ? id : null;
  if (!CODED_ATLAS_TOKENS.get(slug)?.test(token)) return null;
  if (slug === 'unified-agenda') return id;

  // Match the static reader's notation and release rules. Missing metadata can change the URL.
  let notes = notation;
  if (typeof notes === 'string') {
    try {
      notes = JSON.parse(notes);
    } catch {
      return null;
    }
  }
  if (notes === null) notes = [];
  if (!Array.isArray(notes) || !notes.every((note) => typeof note === 'string')) return null;
  let code = slug === 'court' ? notes.find((note) => /^(?:[a-z0-9]+|txctapp13[AB])$/.test(note)) : notes[0];
  if (!code) return slug === 'cfr-title' ? null : id;
  if (slug === 'cfr-title') code += ' CFR';
  const local = tokens(code).join('-');
  if (!local) return null;
  // Both chambers use summary version 00. Explorer disambiguates by release-wide record order.
  if (token === 'billstatus-summary-version-codes' && local === '00') return null;
  if (!SPLIT_ATLAS.has(slug)) return local;
  const release = /^urn:ref:atlas-release:v3:([a-z0-9-]+):[a-f0-9]{64}$/.exec(cleanPart(sourceRelease));
  return release && release[1] === token ? `${release[1]}.${local}` : null;
}

export function ddkNodeKey(slug: string, local: string, resourceUri?: string): (string | number)[] | null {
  const target = ddkTargetForSlug(slug);
  if (!target || !localPart(local, slug.startsWith('spending-'))) return null;
  if (slug === 'agency') {
    const id = agencyNumbers.get(local);
    return id ? [FR + id] : null;
  }
  if (slug === 'usc' || slug === 'cfr') {
    const pair = /^(\d+)-(.+)$/.exec(local);
    return pair ? [Number(pair[1]), slug === 'usc' ? pair[2].replaceAll('_', ' ') : pair[2]] : null;
  }
  if (slug === 'usc-title') {
    const title = Number(local);
    return /^[1-9][0-9]?$/.test(local) && (title <= 52 || title === 54) ? [title] : null;
  }
  if (slug === 'psc') return /^[a-z0-9]{4}$/i.test(local) ? [local.toUpperCase()] : null;
  if (slug === 'naics') {
    const range = /^([0-9]{2})-([0-9]{2})$/.exec(local);
    return (range ? range[1] < range[2] : /^[0-9]{2,6}$/.test(local)) ? [local] : null;
  }
  if (slug === 'county' || slug === 'us-county') return /^[0-9]{5}$/.test(local) ? [local] : null;
  if (slug === 'us-state') return /^[0-9]{2}$/.test(local) ? [local] : null;
  if (slug === 'court') {
    // Atlas UUIDs require notation evidence. The dedicated dataset uses the source ID.
    return resourceUri === undefined && COURT_ID.test(local) ? [COURT_IDS_BY_LOCAL.get(local) ?? local] : null;
  }
  if (slug === 'fec') {
    const [prefix, code, ...rest] = local.split('.');
    const kind = FEC_KIND.get(prefix);
    if (kind === 'party' && code === 'd-c' && !rest.length) return [kind, 'D/C'];
    return kind && typeof code === 'string' && /^[a-z0-9]+$/.test(code) && !rest.length ? [kind, code.toUpperCase()] : null;
  }
  if (target.scheme) {
    if (resourceUri !== undefined) {
      // Opaque coded identifiers need the source row's notation to establish a match.
      return atlasLocal(slug, resourceUri) === local ? [resourceUri] : null;
    }
    const prefix = NATIVE_ATLAS_PREFIX.get(slug);
    // These native IDs have a reversible Explorer spelling without extra row metadata.
    if (prefix && slug !== 'spending-code') {
      const iri = prefix + encodeURIComponent(local.replaceAll('_', ' ')).replace(/[!'()*]/g, (c) =>
        '%' + c.charCodeAt(0).toString(16).toUpperCase());
      // Some data elements use literal underscores. Require their exact IRI.
      if (slug !== 'spending-field' || !local.includes('_')) return [iri];
    }
    const token = NO_CODE_ATLAS.get(slug);
    const iri = `urn:ref:source-concept:v2:${token}:${local}`;
    return token && SOURCE_CONCEPT.test(iri) ? [iri] : null;
  }
  return [local];
}

/** Maps a canonical `deploy/ddk/catalog.py` dataset + key fields to an explorer record key, or `null` if unmapped. */
export function explorerKeyForDataset(
  dataset: string,
  row: Record<string, unknown>,
  primaryKey: Record<string, unknown> | null,
): { key: string; listSlug: string } | null {
  const rawKey = row.key;
  const arr = Array.isArray(rawKey) ? rawKey.map(cleanPart) : [];
  const str = typeof rawKey === 'string' ? rawKey.trim() : '';
  const field = (name: string, index = 0) =>
    cleanPart(primaryKey?.[name]) || arr[index] || (index === 0 ? str : '') || cleanPart(row[name]);

  const simple = SIMPLE_KEYS.get(dataset);
  if (simple) {
    const [listSlug, name] = simple;
    const code = field(name);
    const local = localPart(listSlug === 'psc' ? code.toLowerCase() : code);
    return local && ddkNodeKey(listSlug, local) ? { key: `${listSlug}/${local}`, listSlug } : null;
  }

  switch (dataset) {
    case 'courtlistener-courts': {
      const code = field('court_id');
      const local = COURT_LOCALS_BY_ID.get(code) ?? (COURT_ID.test(code) ? tokens(code).join('-') : null);
      return local ? { key: `court/${local}`, listSlug: 'court' } : null;
    }
    case 'fec-codes': {
      const kind = field('kind');
      const prefix = FEC_PREFIX.get(kind);
      const code = field('code', 1).toLowerCase();
      if (kind === 'party' && code === 'd/c') return { key: 'fec/fec-party.d-c', listSlug: 'fec' };
      return prefix && /^[a-z0-9]+$/.test(code) ? { key: `fec/${prefix}.${code}`, listSlug: 'fec' } : null;
    }
    case 'atlas-concepts': {
      const facets = isRecord(row.facets) ? row.facets : null;
      const metadata = isRecord(row.metadata) ? row.metadata : null;
      const scheme = cleanPart(facets?.scheme ?? row.scheme);
      const keyScheme = cleanPart(primaryKey?.scheme);
      if (scheme && keyScheme && scheme !== keyScheme) return null;
      const listSlug = SCHEME_TO_ATLAS_SLUG.get(scheme || keyScheme);
      if (!listSlug) return null;
      const local = atlasLocal(
        listSlug, field('resource'),
        metadata && Object.hasOwn(metadata, 'notations_json') ? metadata.notations_json : row.notations_json,
        facets?.source_release ?? row.source_release,
      );
      return local ? { key: `${listSlug}/${local}`, listSlug } : null;
    }
    case 'agency-registry-organizations': {
      const iri = cleanPart(primaryKey?.resource_iri) || cleanPart(row.resource_iri) || arr[0] || str;
      const slug = cleanPart(primaryKey?.slug) || cleanPart(row.slug) ||
        (iri.startsWith(FR) ? cleanPart(agencies[iri.slice(FR.length)]) : iri);
      if (!slug || slug.includes(':') || slug.includes('/')) return null;
      return { key: `agency/${slug}`, listSlug: 'agency' };
    }
    case 'agency-projection': {
      const code = cleanPart(primaryKey?.source_value) || str || arr[0] || '';
      if (!code || code.includes('/')) return null;
      return { key: `regsgov/${code}`, listSlug: 'regsgov' };
    }
    case 'laws': {
      const law = cleanPart(primaryKey?.law) || str || arr[0] || '';
      if (!law) return null;
      return { key: law.startsWith('law/') ? law : `law/${law}`, listSlug: 'law' };
    }
    case 'usc-section-names': {
      const title = cleanPart(primaryKey?.title) || arr[0] || '';
      const section = cleanPart(primaryKey?.section) || arr[1] || '';
      if (title && section) return { key: `usc/${title}-${section.replaceAll(' ', '_')}`, listSlug: 'usc' };
      return null;
    }
    case 'cfr-parts':
    case 'cfr-part-agencies': {
      // `cfr-part-agencies` has a 3-part PK `(cfr_title, cfr_part, ecfr_agency)`; explorer keys use only `(cfr_title, cfr_part)`.
      const cfrTitle = cleanPart(primaryKey?.cfr_title) || arr[0] || '';
      const cfrPart = cleanPart(primaryKey?.cfr_part) || arr[1] || '';
      if (cfrTitle && cfrPart) return { key: `cfr/${cfrTitle}-${cfrPart}`, listSlug: 'cfr' };
      return null;
    }
    case 'executive-orders': {
      const eo = cleanPart(primaryKey?.executive_order) || str || arr[0] || '';
      if (!eo || eo.includes('/')) return null;
      return { key: `eo/${eo}`, listSlug: 'eo' };
    }
    case 'omb-control-numbers': {
      const ctrl = cleanPart(primaryKey?.control_number) || str || arr[0] || '';
      if (!ctrl || ctrl.includes('/')) return null;
      return { key: `omb-form/${ctrl}`, listSlug: 'omb-form' };
    }
    default:
      return null;
  }
}

/** Optional live `POST /api/search` for the `refspec` catalog; parses Viewer `results[]` and worker `rows[]`. */
export async function liveSearchRefSpec(
  query: string,
  options: DdkLiveConfig & { limit?: number; dataset?: string; scheme?: string } = {},
): Promise<LiveSearchHit[] | null> {
  const clean = query.trim();
  if (clean.length < 2) return [];
  const catalogId = options.catalogId ?? activeConfig.catalogId;
  const data = await postLiveJson(
    '/api/search',
    {
      catalogId,
      query: clean,
      ...(options.dataset ? { dataset: options.dataset } : {}),
      ...(options.scheme ? { filters: { scheme: [options.scheme] } } : {}),
      limit: options.limit ?? 20,
      page: 1,
    },
    options,
  );
  if (!isRecord(data)) return null;
  const rows = Array.isArray(data.results) ? data.results : Array.isArray(data.rows) ? data.rows : null;
  if (!rows) return null;

  const hits: LiveSearchHit[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    if (!isRecord(row)) continue;
    const locator = isRecord(row.locator) ? row.locator : null;
    const dataset = typeof locator?.dataset === 'string'
      ? locator.dataset
      : typeof row.dataset === 'string'
        ? row.dataset
        : '';
    if (options.dataset && dataset !== options.dataset) continue;
    const primaryKey = locator && isRecord(locator.primaryKey) ? locator.primaryKey : null;
    const resolved = explorerKeyForDataset(dataset, row, primaryKey);
    if (!resolved || seen.has(resolved.key)) continue;
    if (options.scheme && resolved.listSlug !== SCHEME_TO_ATLAS_SLUG.get(options.scheme)) continue;
    const label = typeof row.title === 'string' ? row.title.trim() : typeof row.name === 'string' ? row.name.trim() : '';
    if (!label) continue;
    seen.add(resolved.key);
    const snippet = isRecord(row.snippet) && typeof row.snippet.text === 'string'
      ? row.snippet.text.trim()
      : typeof row.snippet === 'string'
        ? row.snippet.trim()
        : '';
    const code = typeof row.code === 'string' && row.code.trim() ? row.code.trim() : null;
    hits.push({
      key: resolved.key,
      label,
      code,
      listSlug: resolved.listSlug,
      snippet,
      source: 'ddk-search-graph-v2',
    });
  }
  return hits;
}

/** Older catalogs may still expose courts only through their Atlas scheme. */
export async function liveSearchForList(query: string, slug: string, options: DdkLiveConfig = {}) {
  const target = ddkTargetForSlug(slug);
  const hits = await liveSearchRefSpec(query, { ...options, ...target });
  return slug === 'court' && !hits?.length && !options.signal?.aborted
    ? (await liveSearchRefSpec(query, { ...options, dataset: 'atlas-concepts', scheme: ATLAS_CONCEPT_SLUG_TO_SCHEME.court })) ?? hits
    : hits;
}

function toKeyArray(value: unknown): string[] | null {
  if (Array.isArray(value)) return value.map(String);
  if (typeof value === 'string' || (typeof value === 'number' && Number.isSafeInteger(value))) {
    return [String(value)];
  }
  return null;
}

/** Optional live `POST /api/resolve` exact-key lookup for the `refspec` catalog. */
export async function liveResolveRefSpecKey(
  dataset: string,
  key: string | number | (string | number)[],
  options: DdkLiveConfig & {
    indexName?: string;
    fields?: string[];
    keyEncoding?: 'raw' | 'at' | 'hex' | 'colon';
    limit?: number;
  } = {},
): Promise<LiveResolveMatch[] | null> {
  const hasIndex = typeof options.indexName === 'string' && options.indexName.trim().length > 0;
  const hasFields = Array.isArray(options.fields) && options.fields.length > 0;
  if (!hasIndex && !hasFields) return null;

  const catalogId = options.catalogId ?? activeConfig.catalogId;
  const data = await postLiveJson(
    '/api/resolve',
    {
      catalogId,
      dataset,
      ...(hasIndex ? { indexName: options.indexName } : {}),
      ...(hasFields ? { fields: options.fields } : {}),
      key,
      ...(options.keyEncoding ? { keyEncoding: options.keyEncoding } : {}),
      limit: options.limit ?? 10,
    },
    options,
  );
  if (!isRecord(data) || !Array.isArray(data.matches)) return null;
  return data.matches
    .filter(isRecord)
    .map((m) => ({
      dataset: typeof m.dataset === 'string' ? m.dataset : dataset,
      matchedKey: toKeyArray(m.matchedKey) ?? [],
      keyKind: typeof m.keyKind === 'string' ? m.keyKind : 'exact',
      recordStatus: typeof m.recordStatus === 'string' ? m.recordStatus : null,
      successorKey: toKeyArray(m.successorKey),
      payload: isRecord(m.payload) ? m.payload : {},
    }));
}

/** Optional live `POST /api/graph` neighbor lookup for the `refspec` catalog. */
export async function liveGraphNeighborsRefSpec(
  dataset: string,
  key: (string | number)[],
  options: DdkLiveConfig & { direction?: 'out' | 'in' | 'both'; currentOnly?: boolean; limit?: number } = {},
): Promise<LiveGraphNeighbor[] | null> {
  const catalogId = options.catalogId ?? activeConfig.catalogId;
  const data = await postLiveJson(
    '/api/graph',
    {
      catalogId,
      action: 'neighbors',
      node: { dataset, key },
      direction: options.direction ?? 'both',
      currentOnly: options.currentOnly ?? true,
      limit: options.limit ?? 20,
    },
    options,
  );
  if (!isRecord(data) || !Array.isArray(data.neighbors)) return null;
  const out: LiveGraphNeighbor[] = [];
  for (const nb of data.neighbors) {
    if (!isRecord(nb) || !isRecord(nb.target) || typeof nb.target.dataset !== 'string' || !Array.isArray(nb.target.key)) {
      continue;
    }
    const resolved = explorerKeyForDataset(nb.target.dataset, nb.target, null);
    if (!resolved) continue;
    const label = typeof nb.target.label === 'string' && nb.target.label.trim() ? nb.target.label.trim() : resolved.key;
    out.push({
      key: resolved.key,
      name: label,
      edgeId: typeof nb.edgeId === 'string' ? nb.edgeId : '',
      direction: nb.direction === 'in' ? 'in' : 'out',
      external: Boolean(nb.target.external),
      ...(typeof nb.target.externalCatalog === 'string' ? { externalCatalog: nb.target.externalCatalog } : {}),
    });
  }
  return out;
}
