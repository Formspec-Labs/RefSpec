/**
 * Cookie-free product telemetry for RefSpec Explorer (`https://spicygov.ai/api/e`).
 * Strict `ref.formspec.org` host gate, `navigator.sendBeacon` only, zero cookies/storage/fetch,
 * and a hard ban on `/read/` text ever leaving the browser.
 */

const ENDPOINT = 'https://spicygov.ai/api/e';
const PROD_HOST = 'ref.formspec.org';

export type TelemetryEventName =
  | 'view_open' | 'search' | 'result_click' | 'action' | 'data_perf' | 'client_error';

export interface TelemetryPayload {
  event: TelemetryEventName;
  surface?: string;
  route_template?: string;
  item_id?: string;
  query_norm?: string;
  engine_path?: string;
  result_kind?: string;
  action_name?: string;
  status?: string;
  search_id?: string;
  filters?: string;
  referrer_kind?: string;
  latency_ms?: number;
  result_count?: number;
  rank?: number;
  bytes?: number;
  http_status?: number;
}

export interface TelemetryDeps {
  endpoint?: string;
  allowedHost?: string;
  getHostname?: () => string;
  getReferrer?: () => string;
  sendBeacon?: (url: string, data: string) => boolean;
  now?: () => number;
  randomId?: () => string;
}

const URL_RE = /https?:\/\/\S+/i;
const ZIP_RE = /^(\d{3})\d{2}(?:[-\s]\d{4})?$/;
const KEYED_ZIP_RE = /\b(zip(?:code)?[=:\s]+)(\d{3})\d{2}(?:[-\s]?\d{4})?\b/g;
const ZIP4_RE = /\b(\d{3})\d{2}-\d{4}\b/g;
const EMAIL_RE = /(?<![a-z0-9._%+-])[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+/g;
const PII_RE = /\b\d{3}-\d{2}-\d{4}\b|\b\d{9}\b|(?<!\d)(?:\+?1[-.\s]?)?(?:\([2-9]\d{2}\)|[2-9]\d{2})[-.\s]?[2-9]\d{2}[-.\s]?\d{4}(?!\d)/g;
const STREET_RE = /\b\d{1,5}(?:\s+[a-z0-9.'-]+){1,4}\s+(st(?:reet)?|ave(?:nue)?|rd|road|blvd|boulevard|dr(?:ive)?|ln|lane|ct|court|way|pl(?:ace)?|pkwy|parkway|cir(?:cle)?|ter(?:race)?|trl|trail)\b\.?/g;
const NON_STREET_RE = /\b(?:polling|voting|elections?|supreme|district|federal|appeals|circuit|tax|bankruptcy|claims|military|municipal|superior|appellate|registration|voters?|ballot|paper|audit|budget|rights|reform|bill|act|hearings?|congress|senate|house)\b/;
const SIMPLE_ROUTE_RE = /^\/(?:(?:search|connect|path|read|about|rules|writes|agency|why|code|law)\/)?$/;
const SEARCH_ROUTE_RE = /^\/(?:search|rules|writes|agency|why|code|law)\/$/;
const PARAM_ROUTES: Record<string, [string, string]> = {
  '/record/': ['/record/:list', 'id'],
  '/lists/': ['/lists/', 'in'],
  '/list/': ['/list/:id', 'id'],
  '/idea/': ['/idea/:id', 'id'],
};

const clock = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());

export const newSearchId = (): string => {
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
    const b = crypto.getRandomValues(new Uint32Array(2));
    return (b[0].toString(36).padStart(6, '0') + b[1].toString(36).padStart(6, '0')).slice(0, 12);
  }
  return Math.random().toString(36).slice(2, 14);
};

export const isCrossSiteHost = (host: string): boolean =>
  /(?:^|\.)spicygov\.ai$|^vote\.civictechdc\.org$|^civictechdc\.github\.io$/i.test(host);

function referrerKind(ref: string, own: string): string {
  if (!ref) return 'direct';
  try {
    const h = new URL(ref).hostname.toLowerCase();
    return !h ? 'direct'
      : h === own ? 'internal'
      : isCrossSiteHost(h) || /(?:^|\.)formspec\.org$/.test(h) ? 'cross_site'
      : /(?:^|\.)(?:google\.|bing\.com|duckduckgo\.com|yahoo\.com|kagi\.com|brave\.com|perplexity\.ai)/.test(h) ? 'search'
      : /(?:^|\.)(?:ycombinator\.com|reddit\.com|bsky\.app|t\.co|x\.com|twitter\.com|linkedin\.com)$/.test(h) ? 'social'
      : /\.(?:gov|mil)$/.test(h) ? 'gov' : 'external';
  } catch { return 'external'; }
}

export function scrubRefSpecQuery(raw: string): string {
  if (typeof raw !== 'string') return '';
  const text = raw.replace(/[\u0000-\u001f\u007f]+/g, ' ').trim().replace(/\s+/g, ' ').toLowerCase();
  if (!text) return '';
  const url = URL_RE.exec(text);
  if (url) {
    try {
      const rawHost = new URL(url[0]).hostname.toLowerCase();
      if (!rawHost || rawHost.includes(':') || /^\d+(?:\.\d+){3}$/.test(rawHost)) return '[redacted]';
      const h = rawHost.replace(/[^a-z0-9.-]/g, '').replace(/\.+$/, '');
      return h && !/^\d+(?:\.\d+){3}$/.test(h) ? `url:${h}`.slice(0, 120) : '[redacted]';
    } catch { return '[redacted]'; }
  }
  const zip = ZIP_RE.exec(text);
  if (zip) return `zip:${zip[1]}xx`;
  let out = text.replace(KEYED_ZIP_RE, '$1$2xx').replace(ZIP4_RE, 'zip:$1xx');
  if (out.includes('@')) out = out.replace(EMAIL_RE, '[redacted]');
  return out
    .replace(PII_RE, '[redacted]')
    .replace(STREET_RE, (m, s: string) => (/^(?:place|court|drive|way|trail)$/.test(s) && NON_STREET_RE.test(m) ? m : '[redacted]'))
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 120)
    .trimEnd();
}

export function classifyRefSpecRoute(pathname: string, search = ''): { route_template: string; item_id: string } {
  const path = (pathname || '/').replace(/\/?(?:index\.html)?$/, '/') || '/';
  const hit = PARAM_ROUTES[path];
  if (hit) {
    const raw = (new URLSearchParams(search).get(hit[1]) ?? '').trim().slice(0, 96);
    return { route_template: hit[0], item_id: URL_RE.test(raw) || raw.includes('@') ? '' : raw };
  }
  return { route_template: path === '/names/' ? '/search/' : SIMPLE_ROUTE_RE.test(path) ? path : '/404/', item_id: '' };
}

function pack(p: TelemetryPayload): string {
  const o: Record<string, unknown> = { event: p.event };
  const noQ = p.event !== 'search' || p.surface === 'read' || p.action_name === 'read_passage' || /^\/read(?:\/|$)/i.test(p.route_template ?? '');
  for (const [k, v] of Object.entries(p)) {
    if (k === 'event' || v == null || v === '') continue;
    if (k === 'query_norm' || k === 'filters') {
      const s = (k === 'filters' || !noQ) && typeof v === 'string' ? scrubRefSpecQuery(v) : '';
      if (s) o[k] = s;
    } else if (typeof v === 'string') {
      o[k] = v.slice(0, 96);
    } else if (typeof v === 'number' && Number.isFinite(v) && v >= 0 && (v > 0 || (k !== 'rank' && k !== 'http_status'))) {
      o[k] = Math.round(v);
    }
  }
  return JSON.stringify(o);
}

export type EventInput<K extends TelemetryEventName> = Omit<TelemetryPayload, 'event'> & { event?: K };

export function createTelemetry(deps: TelemetryDeps = {}) {
  const endpoint = deps.endpoint ?? ENDPOINT;
  const host = deps.allowedHost ?? PROD_HOST;
  const now = deps.now ?? clock;
  const rand = deps.randomId ?? newSearchId;
  let cold = 0;
  let active: { id: string; surface: string; route: string; engine: string; at: number } | null = null;

  const send = (p: TelemetryPayload): boolean => {
    try {
      const h = deps.getHostname ? deps.getHostname() : typeof window !== 'undefined' ? window.location?.hostname : '';
      if (h !== host) return false;
      const body = pack(p);
      if (deps.sendBeacon) return Boolean(deps.sendBeacon(endpoint, body));
      return typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function' && Boolean(navigator.sendBeacon(endpoint, body));
    } catch { return false; }
  };

  const emit = <K extends 'action' | 'data_perf' | 'client_error'>(event: K) =>
    (input: Omit<EventInput<K>, 'query_norm'>): boolean => send({ ...input, event });

  return {
    trackViewOpen: (input: EventInput<'view_open'>): boolean => {
      if (!SEARCH_ROUTE_RE.test(input.route_template ?? '')) active = null;
      const ref = input.referrer_kind ?? referrerKind(deps.getReferrer ? deps.getReferrer() : typeof document !== 'undefined' ? document.referrer : '', host);
      return send({ ...input, event: 'view_open', referrer_kind: ref });
    },
    trackSearch: (input: EventInput<'search'>): string => {
      const search_id = input.search_id || rand();
      active = { id: search_id, surface: input.surface ?? 'search', route: input.route_template ?? '/search/', engine: input.engine_path ?? 'r2-shard', at: now() };
      send({ ...input, event: 'search', surface: active.surface, route_template: active.route, engine_path: active.engine, search_id });
      return search_id;
    },
    trackResultClick: (input: EventInput<'result_click'>): boolean => send({
      ...input,
      event: 'result_click',
      surface: input.surface ?? active?.surface ?? 'search',
      route_template: input.route_template ?? active?.route ?? '/search/',
      engine_path: input.engine_path ?? active?.engine ?? 'r2-shard',
      search_id: input.search_id ?? active?.id ?? '',
      latency_ms: input.latency_ms ?? (active ? Math.max(0, Math.round(now() - active.at)) : 0),
    }),
    trackAction: emit('action'),
    trackDataPerf: emit('data_perf'),
    trackClientError: emit('client_error'),
    recordColdShardBytes: (n: number): void => { if (typeof n === 'number' && Number.isFinite(n) && n > 0) cold += Math.trunc(n); },
    drainColdShardBytes: (): number => { const n = cold; cold = 0; return n; },
    classifyRefSpecRoute,
    scrubRefSpecQuery,
    newSearchId: rand,
  };
}

export const {
  trackViewOpen, trackSearch, trackResultClick, trackAction, trackDataPerf, trackClientError,
  recordColdShardBytes, drainColdShardBytes,
} = createTelemetry();
