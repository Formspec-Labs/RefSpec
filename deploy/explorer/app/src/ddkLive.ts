/**
 * Optional live `ddk-search-graph-v2` client for RefSpec Explorer.
 *
 * Calls `POST /api/search`, `POST /api/resolve`, and `POST /api/graph` on
 * `https://ddk.spicygov.ai` for the `refspec` catalog and returns `null` on any
 * timeout, offline error, redirect, or invalid response so callers fall back
 * instantly to the bundled ~330 KB gzip static search and ties graph.
 */

export const DDK_LIVE_BASE_URL = 'https://ddk.spicygov.ai';
export const DDK_REFSPEC_CATALOG_ID = 'refspec';
export const DEFAULT_DDK_LIVE_TIMEOUT_MS = 2_000;

export interface DdkLiveConfig {
  baseUrl?: string;
  catalogId?: string;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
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

let activeConfig: Required<Omit<DdkLiveConfig, 'fetchImpl'>> & { fetchImpl?: typeof fetch } = {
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
    return (
      parsed.protocol === 'https:' ||
      (parsed.protocol === 'http:' && (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost'))
    );
  } catch {
    return false;
  }
}

async function postLiveJson(path: string, body: Record<string, unknown>, config?: DdkLiveConfig): Promise<unknown | null> {
  const enabled = config?.enabled ?? activeConfig.enabled;
  if (!enabled) return null;
  const baseUrl = (config?.baseUrl ?? activeConfig.baseUrl).replace(/\/+$/, '');
  const endpoint = `${baseUrl}${path}`;
  if (!isAllowedEndpoint(endpoint)) return null;
  const timeoutMs = config?.timeoutMs ?? activeConfig.timeoutMs;
  const fetchFn = config?.fetchImpl ?? activeConfig.fetchImpl ?? globalThis.fetch;
  if (typeof fetchFn !== 'function') return null;

  try {
    const response = await fetchFn(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
      redirect: 'error',
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (response.redirected || !response.ok) return null;
    return (await response.json()) as unknown;
  } catch {
    return null;
  }
}

const DATASET_TO_LIST: Readonly<Record<string, string>> = {
  'agency-registry-organizations': 'agency',
  'agency-projection': 'agency',
  'agency-anchors': 'agency',
  'usc-popular-names': 'law',
  'usc-sections': 'usc',
  'ecfr-agencies': 'ecfr-agency',
  'cfr-part-agencies': 'cfr',
  'omb-agency-codes': 'omb',
};

function keyFromRow(row: Record<string, unknown>, dataset: string): string {
  const listSlug = DATASET_TO_LIST[dataset] ?? dataset;
  const rawKey = row.key;
  if (typeof rawKey === 'string' && rawKey.trim()) {
    return rawKey.includes('/') ? rawKey.trim() : `${listSlug}/${rawKey.trim()}`;
  }
  if (Array.isArray(rawKey) && rawKey.length > 0) {
    const joined = rawKey.map((part) => String(part).trim()).filter(Boolean).join('/');
    if (joined) return joined.includes('/') && rawKey.length > 1 ? `${listSlug}/${joined}` : `${listSlug}/${joined}`;
  }
  return '';
}

/** Optional live `POST /api/search` for the `refspec` catalog; returns `null` when offline. */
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
  const rows = Array.isArray(data.rows) ? data.rows : Array.isArray(data.results) ? data.results : null;
  if (!rows) return null;

  const hits: LiveSearchHit[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    if (!isRecord(row)) continue;
    const dataset = typeof row.dataset === 'string' ? row.dataset : '';
    const key = keyFromRow(row, dataset);
    const label = typeof row.title === 'string' ? row.title.trim() : typeof row.name === 'string' ? row.name.trim() : '';
    if (!key || !label || seen.has(key)) continue;
    seen.add(key);
    const listSlug = DATASET_TO_LIST[dataset] ?? key.split('/')[0] ?? dataset;
    const snippet = isRecord(row.snippet) && typeof row.snippet.text === 'string'
      ? row.snippet.text.trim()
      : typeof row.snippet === 'string'
        ? row.snippet.trim()
        : '';
    const code = typeof row.code === 'string' && row.code.trim() ? row.code.trim() : null;
    hits.push({ key, label, code, listSlug, snippet, source: 'ddk-search-graph-v2' });
  }
  return hits;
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
  const catalogId = options.catalogId ?? activeConfig.catalogId;
  const data = await postLiveJson(
    '/api/resolve',
    {
      catalogId,
      dataset,
      ...(options.indexName ? { indexName: options.indexName } : {}),
      ...(options.fields ? { fields: options.fields } : {}),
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
      matchedKey: Array.isArray(m.matchedKey) ? m.matchedKey.map(String) : [],
      keyKind: typeof m.keyKind === 'string' ? m.keyKind : 'exact',
      recordStatus: typeof m.recordStatus === 'string' ? m.recordStatus : null,
      successorKey: Array.isArray(m.successorKey) ? m.successorKey.map(String) : null,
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
    const targetKey = keyFromRow({ key: nb.target.key }, nb.target.dataset);
    if (!targetKey) continue;
    const label = typeof nb.target.label === 'string' && nb.target.label.trim() ? nb.target.label.trim() : targetKey;
    out.push({
      key: targetKey,
      name: label,
      edgeId: typeof nb.edgeId === 'string' ? nb.edgeId : '',
      direction: nb.direction === 'in' ? 'in' : 'out',
      external: Boolean(nb.target.external),
      ...(typeof nb.target.externalCatalog === 'string' ? { externalCatalog: nb.target.externalCatalog } : {}),
    });
  }
  return out;
}
