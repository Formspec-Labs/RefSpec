import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { gzipSync } from 'node:zlib';
import { DATA_BASE } from './src/config.ts';
import { bytes, MANIFEST_FILE, start } from './src/data.ts';
import {
  classifyRefSpecRoute,
  createTelemetry,
  drainColdShardBytes,
  isCrossSiteHost,
  newSearchId,
  recordColdShardBytes,
  scrubRefSpecQuery,
  trackAction,
  trackClientError,
  trackDataPerf,
  trackResultClick,
  trackSearch,
  trackViewOpen,
} from './src/telemetry.ts';

test('strict ref.formspec.org hostname gate is a 100% no-op in Node, localhost, and foreign hosts', (t) => {
  const fetchCalls: string[] = [];
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    fetchCalls.push(String(url));
    throw new Error('Telemetry must never call fetch');
  });

  // Default exports in Node (no window) must silently no-op and never call fetch.
  assert.equal(trackViewOpen({ route_template: '/', surface: 'home' }), false);
  assert.ok(trackSearch({ query_norm: 'clean water', result_count: 3 }).length > 0);
  assert.equal(trackResultClick({ item_id: 'cfr/40-112', result_kind: 'cfr', rank: 1 }), false);
  assert.equal(trackAction({ surface: 'read', route_template: '/read/', action_name: 'read_passage', result_count: 2 }), false);
  assert.equal(trackDataPerf({ surface: 'boot', engine_path: 'r2-shard', status: 'ok', latency_ms: 12 }), false);
  assert.equal(trackClientError({ surface: 'search', status: 'TypeError' }), false);
  assert.deepEqual(fetchCalls, []);

  // DI host gate rejects localhost, loopback, spoofs, and subdomains.
  const sent: [url: string, body: string][] = [];
  for (const host of ['', 'localhost', '127.0.0.1', 'staging.ref.formspec.org', 'ref.formspec.org.example.com', 'evil.org']) {
    const tel = createTelemetry({
      getHostname: () => host,
      sendBeacon: (u, d) => { sent.push([u, d]); return true; },
    });
    assert.equal(tel.trackViewOpen({ route_template: '/', surface: 'home' }), false, host);
    tel.trackSearch({ query_norm: 'epa', result_count: 1 });
    assert.equal(tel.trackAction({ action_name: 'outbound_source', item_id: 'www.ecfr.gov' }), false, host);
  }
  assert.equal(sent.length, 0);

  // Exact production host sends plain JSON string to https://spicygov.ai/api/e only.
  const prod = createTelemetry({
    getHostname: () => 'ref.formspec.org',
    getReferrer: () => '',
    sendBeacon: (u, d) => { sent.push([u, d]); return true; },
  });
  assert.equal(prod.trackViewOpen({ route_template: '/', surface: 'home' }), true);
  assert.equal(sent.length, 1);
  assert.equal(sent[0][0], 'https://spicygov.ai/api/e');
  assert.equal(typeof sent[0][1], 'string');
  assert.deepEqual(JSON.parse(sent[0][1]), {
    event: 'view_open',
    route_template: '/',
    surface: 'home',
    referrer_kind: 'direct',
  });
  assert.deepEqual(fetchCalls, []);

  // Exceptions inside sendBeacon are caught silently with zero console output.
  const throwing = createTelemetry({
    getHostname: () => 'ref.formspec.org',
    sendBeacon: () => { throw new Error('beacon blocked'); },
  });
  assert.equal(throwing.trackAction({ action_name: 'path_win', result_count: 4 }), false);
});

test('scrubRefSpecQuery scrubs URLs, ZIPs, and PII while preserving legal citations and civic phrases', () => {
  // URLs collapse to url:<host> (or [redacted] for IPv4/IPv6/malformed).
  assert.equal(scrubRefSpecQuery('https://user:pass@www.EPA.gov:8443/water?token=secret#top'), 'url:www.epa.gov');
  assert.equal(scrubRefSpecQuery('see http://example.org/private/page'), 'url:example.org');
  assert.equal(scrubRefSpecQuery('http://192.168.1.1/admin'), '[redacted]');
  assert.equal(scrubRefSpecQuery('http://[::1]/admin'), '[redacted]');

  // Standalone 5-digit, delimited 9-digit, keyed, and embedded ZIP+4 collapse to zip:<3>xx.
  assert.equal(scrubRefSpecQuery('20001'), 'zip:200xx');
  assert.equal(scrubRefSpecQuery('20001-1234'), 'zip:200xx');
  assert.equal(scrubRefSpecQuery('20001 1234'), 'zip:200xx');
  assert.equal(scrubRefSpecQuery('zip=90210'), 'zip=902xx');
  assert.equal(scrubRefSpecQuery('zipcode: 90210-4321'), 'zipcode: 902xx');
  assert.equal(scrubRefSpecQuery('voting rules 20001-1234'), 'voting rules zip:200xx');

  // Emails, SSNs, phones, and street addresses are redacted.
  assert.equal(scrubRefSpecQuery('jane.doe@example.com'), '[redacted]');
  assert.equal(scrubRefSpecQuery('contact bob@agency.gov about rule'), 'contact [redacted] about rule');
  assert.equal(scrubRefSpecQuery('123-45-6789'), '[redacted]');
  assert.equal(scrubRefSpecQuery('123456789'), '[redacted]');
  assert.equal(scrubRefSpecQuery('(202) 555-0199'), '[redacted]');
  assert.equal(scrubRefSpecQuery('+1-202-555-0199'), '[redacted]');
  assert.equal(scrubRefSpecQuery('2025550199'), '[redacted]');
  assert.equal(scrubRefSpecQuery('1600 Pennsylvania Ave'), '[redacted]');
  assert.equal(scrubRefSpecQuery('123 Main St'), '[redacted]');
  assert.equal(scrubRefSpecQuery('456 Oak Court'), '[redacted]');

  // Legal citations, OMB numbers, LCSH IDs, and civic phrases remain intact.
  for (const [input, expected] of [
    ['42 U.S.C. 7401', '42 u.s.c. 7401'],
    ['40 CFR 60', '40 cfr 60'],
    ['P.L. 117-58', 'p.l. 117-58'],
    ['2024 Supreme Court', '2024 supreme court'],
    ['2024 bankruptcy court', '2024 bankruptcy court'],
    ['2024 paper trail', '2024 paper trail'],
    ['2024 polling place', '2024 polling place'],
    ['2024 voter registration drive', '2024 voter registration drive'],
    ['OMB 0579-0146', 'omb 0579-0146'],
    ['sh85018593', 'sh85018593'],
  ]) {
    assert.equal(scrubRefSpecQuery(input), expected, input);
  }

  // Length is capped at 120 characters.
  const longQuery = 'environmental protection agency regulation '.repeat(5);
  const scrubbed = scrubRefSpecQuery(longQuery);
  assert.ok(scrubbed.length <= 120);
  assert.equal(scrubbed, scrubbed.trimEnd());

  // Linear-time ReDoS regression: pathological email/long-token inputs must finish in < 20 ms.
  for (const pathological of ['a'.repeat(20_000), `${'a@'.repeat(2000)}b`]) {
    const started = performance.now();
    const out = scrubRefSpecQuery(pathological);
    const elapsed = performance.now() - started;
    assert.ok(elapsed < 20, `scrubRefSpecQuery took ${elapsed.toFixed(1)}ms on length ${pathological.length}`);
    assert.ok(out.length <= 120);
  }
});

test('RefSpec /read/ payload strictly omits query_norm and never transmits user passage text', () => {
  const sent: Record<string, unknown>[] = [];
  const tel = createTelemetry({
    getHostname: () => 'ref.formspec.org',
    sendBeacon: (_u, body) => { sent.push(JSON.parse(body)); return true; },
  });

  // Normal /read/ telemetry emits only count + latency.
  tel.trackAction({
    surface: 'read',
    route_template: '/read/',
    action_name: 'read_passage',
    result_count: 7,
    latency_ms: 41.6,
  });
  assert.deepEqual(sent[0], {
    event: 'action',
    surface: 'read',
    route_template: '/read/',
    action_name: 'read_passage',
    result_count: 7,
    latency_ms: 42,
  });
  assert.equal('query_norm' in sent[0], false);

  // Defense-in-depth: even a mistaken search call on /read/ strips query_norm completely.
  const secret = 'Confidential medical draft about Jane Doe at 123 Main St';
  tel.trackSearch({
    surface: 'read',
    route_template: '/read/',
    query_norm: secret,
    result_count: 3,
  });
  assert.equal('query_norm' in sent[1], false);
  assert.equal(JSON.stringify(sent[1]).includes('Confidential'), false);

  // Static audit: src/read.tsx never passes passage text/draft/query_norm to telemetry,
  // and src/telemetry.ts never uses fetch, cookies, storage, or console.
  const readSource = readFileSync(new URL('./src/read.tsx', import.meta.url), 'utf8');
  const readTrack = readSource.slice(readSource.indexOf('trackAction('));
  const readCall = readTrack.slice(0, readTrack.indexOf('});') + 3);
  assert.doesNotMatch(readCall, /\b(text|draft|query_norm|item_id)\b/);

  const telCode = readFileSync(new URL('./src/telemetry.ts', import.meta.url), 'utf8')
    .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');
  assert.doesNotMatch(telCode, /\b(fetch|localStorage|sessionStorage|cookie|console)\b/);

  // Autocomplete pickers in connected.tsx and path.tsx remain uninstrumented.
  const connectedSource = readFileSync(new URL('./src/connected.tsx', import.meta.url), 'utf8');
  const finderFn = connectedSource.slice(connectedSource.indexOf('function Finder('), connectedSource.indexOf('function Picked('));
  assert.doesNotMatch(finderFn, /\btrack(ViewOpen|Search|ResultClick|Action|DataPerf|ClientError)\b/);

  const pathSource = readFileSync(new URL('./src/path.tsx', import.meta.url), 'utf8');
  const pickerFn = pathSource.slice(pathSource.indexOf('function SubjectPicker('), pathSource.indexOf('function FreePlay('));
  assert.doesNotMatch(pickerFn, /\btrack(ViewOpen|Search|ResultClick|Action|DataPerf|ClientError)\b/);
});

test('cold-shard byte aggregator batches cold reads into one drain with zero per-shard beacons', async (t) => {
  const sent: Record<string, unknown>[] = [];
  const tel = createTelemetry({
    getHostname: () => 'ref.formspec.org',
    sendBeacon: (_u, body) => { sent.push(JSON.parse(body)); return true; },
  });

  tel.recordColdShardBytes(1200);
  tel.recordColdShardBytes(3400.9);
  tel.recordColdShardBytes(0);
  tel.recordColdShardBytes(-50);
  tel.recordColdShardBytes(Number.NaN);
  assert.equal(sent.length, 0);
  assert.equal(tel.drainColdShardBytes(), 4600);
  assert.equal(tel.drainColdShardBytes(), 0);

  // Verify data.ts bytes() counts cold misses once and skips LRU cache hits.
  drainColdShardBytes();
  const payload = new Uint8Array(256).fill(7);
  const requests: string[] = [];
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    requests.push(String(path));
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) {
      return Response.json({ format: 3, avgLength: 1, version: 'tel-fixture', lists: [], words: [] });
    }
    return new Response(new Uint8Array(gzipSync(payload)));
  });
  await start();
  await bytes('k/0');
  assert.equal(drainColdShardBytes(), 256);
  // Warm LRU hit must not add cold bytes or fetch again.
  await bytes('k/0');
  assert.equal(drainColdShardBytes(), 0);
  assert.equal(requests.length, 2);

  // Default recordColdShardBytes / drainColdShardBytes also work independently.
  recordColdShardBytes(512);
  assert.equal(drainColdShardBytes(), 512);
  assert.equal(drainColdShardBytes(), 0);
});

test('search_id correlates search to result_click with elapsed latency and clears on route leave', () => {
  let now = 1000;
  const sent: Record<string, unknown>[] = [];
  const tel = createTelemetry({
    getHostname: () => 'ref.formspec.org',
    getReferrer: () => 'https://www.google.com/search?q=clean+water',
    now: () => now,
    randomId: () => 'abc123def456',
    sendBeacon: (_u, body) => { sent.push(JSON.parse(body)); return true; },
  });

  // newSearchId() generates non-empty <=16-char alphanumeric IDs.
  const idA = newSearchId();
  const idB = newSearchId();
  assert.match(idA, /^[a-z0-9]{8,16}$/);
  assert.notEqual(idA, idB);

  const sid = tel.trackSearch({
    surface: 'search',
    route_template: '/search/',
    query_norm: '42 U.S.C. 7401',
    engine_path: 'r2-shard',
    result_count: 14,
    status: 'ok',
    bytes: 4096,
    latency_ms: 18,
    filters: 'list=cfr',
  });
  assert.equal(sid, 'abc123def456');
  assert.deepEqual(sent[0], {
    event: 'search',
    surface: 'search',
    route_template: '/search/',
    query_norm: '42 u.s.c. 7401',
    engine_path: 'r2-shard',
    result_count: 14,
    status: 'ok',
    bytes: 4096,
    latency_ms: 18,
    search_id: 'abc123def456',
    filters: 'list=cfr',
  });

  now = 2450;
  tel.trackResultClick({ item_id: 'cfr/40-60', result_kind: 'cfr', rank: 2 });
  assert.deepEqual(sent[1], {
    event: 'result_click',
    surface: 'search',
    route_template: '/search/',
    engine_path: 'r2-shard',
    item_id: 'cfr/40-60',
    result_kind: 'cfr',
    rank: 2,
    search_id: 'abc123def456',
    latency_ms: 1450,
  });

  // Live match click overrides engine_path while retaining active search_id.
  now = 2900;
  tel.trackResultClick({ item_id: 'court/txctapp13b', result_kind: 'live', rank: 1, engine_path: 'ddk-search' });
  assert.equal(sent[2].search_id, 'abc123def456');
  assert.equal(sent[2].engine_path, 'ddk-search');
  assert.equal(sent[2].latency_ms, 1900);

  // Navigating to a record page emits view_open with referrer_kind and clears active search_id.
  tel.trackViewOpen({ route_template: '/record/:list', item_id: 'cfr/40-60', surface: 'record' });
  assert.equal(sent[3].referrer_kind, 'search');
  tel.trackResultClick({ item_id: 'law/95-217', result_kind: 'law', rank: 1 });
  assert.equal('search_id' in sent[4], false);

  // Zero-result search preserves result_count: 0 (never dropped as falsy).
  tel.trackSearch({ query_norm: 'zzqx', result_count: 0, status: 'zero', bytes: 0, latency_ms: 5 });
  assert.equal(sent[5].result_count, 0);
  assert.equal(sent[5].status, 'zero');
});

test('classifyRefSpecRoute and cross-site host helpers normalize every RefSpec route cleanly', () => {
  const cases: [pathname: string, search: string, expected: { route_template: string; item_id: string }][] = [
    ['/', '', { route_template: '/', item_id: '' }],
    ['/index.html', '', { route_template: '/', item_id: '' }],
    ['/search/', '?q=secret+query&in=cfr', { route_template: '/search/', item_id: '' }],
    ['/names/', '?q=epa', { route_template: '/search/', item_id: '' }],
    ['/record/', '?id=cfr/40-112', { route_template: '/record/:list', item_id: 'cfr/40-112' }],
    ['/record/index.html', '?id=agency/epa', { route_template: '/record/:list', item_id: 'agency/epa' }],
    ['/record/', '?id=https://evil.example/leak', { route_template: '/record/:list', item_id: '' }],
    ['/lists/', '', { route_template: '/lists/', item_id: '' }],
    ['/lists/', '?in=regulations', { route_template: '/lists/', item_id: 'regulations' }],
    ['/list/', '?id=cfr&page=4', { route_template: '/list/:id', item_id: 'cfr' }],
    ['/idea/', '?id=lcsh/sh85027699', { route_template: '/idea/:id', item_id: 'lcsh/sh85027699' }],
    ['/connect/', '?a=agency/epa&b=law/95-217', { route_template: '/connect/', item_id: '' }],
    ['/path/', '?from=lcsh/a&to=lcsh/b', { route_template: '/path/', item_id: '' }],
    ['/read/', '', { route_template: '/read/', item_id: '' }],
    ['/rules/', '?q=oil+pollution', { route_template: '/rules/', item_id: '' }],
    ['/writes/', '?q=epa', { route_template: '/writes/', item_id: '' }],
    ['/agency/', '?q=mms', { route_template: '/agency/', item_id: '' }],
    ['/why/', '?q=40+cfr+112', { route_template: '/why/', item_id: '' }],
    ['/code/', '?q=01001', { route_template: '/code/', item_id: '' }],
    ['/law/', '?q=obamacare', { route_template: '/law/', item_id: '' }],
    ['/about/', '', { route_template: '/about/', item_id: '' }],
    ['/does-not-exist/private', '', { route_template: '/404/', item_id: '' }],
  ];
  for (const [pathname, search, expected] of cases) {
    assert.deepEqual(classifyRefSpecRoute(pathname, search), expected, `${pathname}${search}`);
  }

  for (const host of ['spicygov.ai', 'ddk.spicygov.ai', 'congress.spicygov.ai', 'vote.civictechdc.org', 'civictechdc.github.io']) {
    assert.equal(isCrossSiteHost(host), true, host);
  }
  for (const host of ['www.ecfr.gov', 'uscode.house.gov', 'github.com', 'evil-spicygov.ai', 'formspec.org']) {
    assert.equal(isCrossSiteHost(host), false, host);
  }
});
