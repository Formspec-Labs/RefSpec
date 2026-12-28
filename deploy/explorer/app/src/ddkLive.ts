/**
 * Optional live `ddk-search-graph-v2` client for RefSpec Explorer.
 *
 * Calls `POST /api/search`, `POST /api/resolve`, and `POST /api/graph` on
 * `https://ddk.spicygov.ai` for the `refspec` catalog and returns `null` on any
 * timeout, offline error, redirect, oversized payload, or invalid response so
 * callers fall back instantly to the bundled ~330 KB gzip static search and ties graph.
 */

import agencies from '../agencies.ts';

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
};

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

export function ddkNodeKey(slug: string, local: string): (string | number)[] | null {
  if (!local) return null;
  if (slug === 'agency') {
    const id = agencyNumbers.get(local);
    return id ? [FR + id] : null;
  }
  if (slug === 'usc' || slug === 'cfr') {
    const pair = /^(\d+)-(.+)$/.exec(local);
    return pair ? [Number(pair[1]), slug === 'usc' ? pair[2].replaceAll('_', ' ') : pair[2]] : null;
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

  switch (dataset) {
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
  options: DdkLiveConfig & { limit?: number; dataset?: string } = {},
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
    const primaryKey = locator && isRecord(locator.primaryKey) ? locator.primaryKey : null;
    const resolved = explorerKeyForDataset(dataset, row, primaryKey);
    if (!resolved || seen.has(resolved.key)) continue;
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
    const resolved = explorerKeyForDataset(nb.target.dataset, { key: nb.target.key }, null);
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
