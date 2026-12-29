import assert from 'node:assert/strict';
import { test } from 'node:test';
import { setImmediate } from 'node:timers/promises';
import { liveNote, watchLivePaths } from './src/connect.ts';
import {
  liveGraphNeighbors, liveGraphPaths, liveGraphPathsWithStatus, parseIdeasCsr,
  type LiveGraphOptions, type LiveGraphPathsRequest, type LiveGraphPathsStatus,
} from './src/fastGraph.ts';

// Frozen bytes from graph_csr_export.pack_ideas_csr(IDEAS) in test_graph_csr_export.py
// and its lossless short form. Node tests need neither Python nor the built site.
const full = Buffer.from(
  'UkZHUjAwMDEBAAAABgAAAAoAAAABAAAAAAAAAAAAAAACAAAABAAAAAYAAAAIAAAACgAAAAoAAAABAAAAAgAAAAAAAAADAAAA' +
  'BAAAAAAAAAABAAAABAAAAAIAAAADAAAADAAAAAIAAAANAAAAAQAAAAAAAAACAAAAAAAAAAAAAAABAAAAAQAAAG4AAAB7Imtl' +
  'eXMiOlsiYSIsImIiLCJjIiwiZCIsImUiLCJmIl0sIm5hbWVzIjpbIkNhY2FvIiwiUGxhbnRzIiwiQ29jb2EiLCJDaG9j' +
  'b2xhdGUiLCJGb29kIiwi6ZuqIl0sInZpYSI6WyJDYWbDqSJdfQ==', 'base64');
const compact = Buffer.from(
  'UkZHQzAwMDEBAAAABgAAAAUAAAABAAAAAAAAAAIAAAABAAIAAAAAAAEAAgAEAAEABAAMAAIAAAAAAAAAbgAAAHsia2V5cyI6' +
  'WyJhIiwiYiIsImMiLCJkIiwiZSIsImYiXSwibmFtZXMiOlsiQ2FjYW8iLCJQbGFudHMiLCJDb2NvYSIsIkNob2NvbGF0' +
  'ZSIsIkZvb2QiLCLpm6oiXSwidmlhIjpbIkNhZsOpIl19', 'base64');

for (const raw of [full, compact]) {
  test(raw.toString('ascii', 0, 8) + ' preserves Idea indexes, bridges and shortest routes', () => {
    const padded = Buffer.concat([Buffer.of(1), raw, Buffer.of(0)]);
    const g = parseIdeasCsr(padded.subarray(1, -1));
    padded.fill(0);
    assert.equal(g.numNodes, 6);
    assert.equal(g.numEdges, 10);
    assert.equal(g.names[5], '雪');
    const plants = { index: 1, key: 'b', name: 'Plants', kind: 'w', derived: true, via: 'Café' };
    const cocoa = { index: 2, key: 'c', name: 'Cocoa', kind: 's', derived: false };
    assert.deepEqual(g.neighborsOf(0), [plants, cocoa]);
    assert.deepEqual(g.neighborsOf(0, { allowDerived: false }), [cocoa]);
    assert.deepEqual(g.neighborsOf(5), []);
    assert.deepEqual(g.shortestPath(0, 3), [
      { index: 0, key: 'a', name: 'Cacao', kind: null, derived: false },
      plants, { index: 3, key: 'd', name: 'Chocolate', kind: 'v', derived: false },
    ]);
    assert.deepEqual(g.shortestPath(3, 0)?.at(-1),
      { index: 0, key: 'a', name: 'Cacao', kind: 'v', derived: true, via: 'Café' });
    assert.deepEqual(g.shortestPath(0, 3, { allowDerived: false })?.map(s => s.index), [0, 2, 4, 3]);
    assert.equal(g.shortestPath(0, 3, { maxHops: 2, allowDerived: false }), null);
    assert.equal(g.shortestPath(0, 3, { maxHops: 1 }), null);
    assert.equal(g.shortestPath(0, 5), null);
    assert.equal(g.shortestPath(5, 5, { maxHops: 0 })?.length, 1);
    assert.deepEqual(g.distancesTo(3), Int16Array.of(2, 1, 2, 0, 1, -1));
    assert.deepEqual(g.distancesTo(3, { allowDerived: false }), Int16Array.of(3, 1, 2, 0, 1, -1));
    assert.deepEqual(g.distancesTo(3, { maxHops: 1 }), Int16Array.of(-1, 1, -1, 0, 1, -1));
    assert.equal(g.suggestReachablePair(5, 1), null);
    assert.equal(g.suggestReachablePair(0), null);
    assert.deepEqual(g.suggestReachablePair(0, 3, 3, false), [0, 3, 3]);
    assert.throws(() => g.suggestReachablePair(0, 0, 3), RangeError);
    assert.throws(() => g.suggestReachablePair(0, -1, 3), RangeError);
    const [start, goal, hops] = g.suggestReachablePair(0, 2, 2)!;
    assert.equal(start, 0);
    assert.equal(hops, 2);
    assert.equal(g.shortestPath(start, goal)?.length, 3);
    assert.throws(() => g.neighborsOf(-1), RangeError);
    assert.throws(() => g.shortestPath(0, 6), RangeError);
    assert.throws(() => g.distancesTo(0, { maxHops: 1.5 }), RangeError);
    assert.throws(() => g.suggestReachablePair(NaN), RangeError);
  });
}

// Rows list destinations, optionally paired with an edge word. The default
// is a direct w link. 12/13 are derived w/v links and 2 is direct sideways.
type Links = (number | [number, number])[][];
function synthetic(rows: Links) {
  const offsets = [0], targets: number[] = [], meta: number[] = [];
  for (const row of rows) {
    for (const link of row) {
      const [dest, word] = typeof link === 'number' ? [link, 0] : link;
      targets.push(dest);
      meta.push(word);
    }
    offsets.push(targets.length);
  }
  const keys = rows.map((_, i) => String(i));
  const via = meta.some(word => word & 4) ? ['Bridge'] : [];
  const tail = Buffer.from(JSON.stringify({ keys, names: keys, via }));
  const words = [1, rows.length, targets.length, via.length, 0, ...offsets, ...targets, ...meta, tail.length];
  const bytes = Buffer.alloc(8 + 4 * words.length);
  bytes.write('RFGR0001');
  words.forEach((word, i) => bytes.writeUInt32LE(word, 8 + 4 * i));
  return parseIdeasCsr(Uint8Array.from(Buffer.concat([bytes, tail])).buffer);
}

const ties: [string, Links, number[]][] = [
  ['direct beats a cheaper bridge', [[[1, 12], [2, 2]], [3], [3, 4, 5], [], [], []], [0, 2, 3]],
  ['avoid a hub', [[1, 2], [3, 4, 5], [3], [], [], []], [0, 2, 3]],
  // Degrees (1,3) cost less than (4,1). Charging the meeting node twice reverses the result.
  ['count the forward meeting once', [[1, 2], [3], [4, 6, 7, 8], [5, 6, 7], [5], [], [], [], []], [0, 1, 3, 5]],
  ['count the reverse meeting once', [[1, 2, 9], [3, 6, 7], [4], [5], [5, 6, 7, 8], [], [], [], [], []], [0, 1, 3, 5]],
  ['later forward parent', [[1, 2], [[3, 13]], [3], [4], [5], [], [5]], [0, 2, 3, 4, 5]],
  ['later reverse parent', [[1, 2, 3], [4], [], [], [[5, 12], 6], [7], [7], []], [0, 1, 4, 6, 7]],
  ['cheaper prefix at merge', [[1, 2], [3, 7, 8], [3], [4], [5], [], [5], [], []], [0, 2, 3, 4, 5]],
  ['cheaper suffix at merge', [[1, 2, 3], [4], [], [], [5, 6], [7, 8, 9], [7], [], [], []], [0, 1, 4, 6, 7]],
  ['full prefix at crossing', [[2, 1], [4], [3], [5], [6], [7], [7], []], [0, 1, 4, 6, 7]],
  ['full prefix at merge', [[2, 1], [4], [3], [5], [5], [6], [7], [], [7]], [0, 1, 4, 5, 6, 7]],
  ['suffix at merge', [[1, 2, 3], [4], [], [], [5, 6], [8], [7], [9], [9], []], [0, 1, 4, 5, 8, 9]],
  ['mixed incoming kinds', [[2, 1], [[3, 2]], [3], []], [0, 1, 3]],
  // (1 + 2)(23 + 2) = (3 + 2)(13 + 2), but per-node floors give 6378 vs 6377.
  ['floor before summing', [
    [1, 2], [3], [4, 6, 7], [5, ...Array.from({ length: 22 }, (_, i) => 6 + i)],
    [5, ...Array.from({ length: 12 }, (_, i) => 6 + i)], ...Array.from({ length: 23 }, () => []),
  ], [0, 2, 4, 5]],
];
for (const [name, rows, expected] of ties) {
  test('shortest path preference — ' + name, () => {
    const g = synthetic(rows);
    const goal = expected.at(-1)!;
    for (const allowDerived of [true, false]) {
      const path = g.shortestPath(0, goal, { maxHops: expected.length - 1, allowDerived });
      assert.deepEqual(path?.map(s => s.index), expected);
      assert.ok(path?.every(s => !s.derived));
    }
  });
}

test('one bridge beats two even when both routes need a bridge', () => {
  const g = synthetic([[[1, 12], [2, 12]], [[3, 13]], [[3, 2]], []]);
  assert.deepEqual(g.shortestPath(0, 3)?.map(s => [s.index, s.derived]), [[0, false], [2, true], [3, false]]);
  assert.equal(g.shortestPath(0, 3, { allowDerived: false }), null);
});

test('one-way links keep their forward kind and via when the smaller frontier walks backwards', () => {
  // 0 -> {1,2}, 1 -> 3 (derived), 2 -> 4 -> 3. Node 3 has no outgoing links.
  const graph = synthetic([[1, [2, 2]], [[3, 13]], [4], [], [[3, 1]], []]);
  assert.deepEqual(graph.shortestPath(0, 3)?.at(-1),
    { index: 3, key: '3', name: '3', kind: 'v', derived: true, via: 'Bridge' });
  assert.equal(graph.shortestPath(3, 0), null);
  assert.deepEqual(graph.distancesTo(0), Int16Array.of(0, -1, -1, -1, -1, -1));
  assert.deepEqual(graph.distancesTo(3, { allowDerived: false }), Int16Array.of(3, -1, 2, 0, 1, -1));
  assert.deepEqual(graph.suggestReachablePair(4, 1, 1), [4, 3, 1]);
  assert.deepEqual(graph.suggestReachablePair(1, 1, 1), [1, 3, 1]);
  assert.equal(graph.suggestReachablePair(1, 1, 1, false), null);
  for (const allowDerived of [false, true]) {
    for (let end = 0; end < graph.numNodes; end++) {
      for (const maxHops of [0, 1, 2, 3]) {
        const opts = { allowDerived, maxHops };
        graph.distancesTo(end, opts).forEach((d, i) => {
          assert.equal(graph.shortestPath(i, end, opts)?.length ?? 0, d + 1);
        });
      }
    }
  }
});

test('a UTF-8 BOM is invalid even with the correct label byte count', () => {
  for (const data of [full, compact]) {
    const at = data.indexOf('{"keys"');
    const copy = Buffer.concat([data.subarray(0, at), Buffer.of(0xef, 0xbb, 0xbf), data.subarray(at)]);
    copy.writeUInt32LE(copy.length - at, at - 4);
    assert.throws(() => parseIdeasCsr(copy), SyntaxError);
  }
});

test('reject truncated, oversized, misindexed, and corrupt graphs before querying', () => {
  for (const data of [full, compact]) {
    for (let size = 0; size < data.length; size++) assert.throws(() => parseIdeasCsr(data.subarray(0, size)));
    assert.throws(() => parseIdeasCsr(Buffer.concat([data, Buffer.of(0)])));
  }
  for (const [offset, value] of [
    [0, 0], [8, 0], [12, 0xffffffff], [16, 9], [20, 0], [24, 1], [28, 1], [36, 1], [52, 9],
    [56, 6], [96, 3], [96, 4], [96, 8], [96, 20], [136, 0], [140, 0xff],
  ]) {
    const copy = Buffer.from(full);
    copy.writeUInt32LE(value, offset);
    assert.throws(() => parseIdeasCsr(copy), 'at byte ' + offset);
  }
  for (const [offset, value] of [[28, 3], [40, 6], [40, 0], [50, 1], [50, 3]]) {
    const copy = Buffer.from(compact);
    copy.writeUInt16LE(value, offset);
    assert.throws(() => parseIdeasCsr(copy));
  }
  const labels = JSON.parse(full.subarray(140).toString());
  for (const change of [{ names: [] }, { keys: Array(6).fill('a') }, { via: [false] }, { extra: 1 }]) {
    const tail = Buffer.from(JSON.stringify({ ...labels, ...change }));
    const copy = Buffer.concat([full.subarray(0, 140), tail]);
    copy.writeUInt32LE(tail.length, 136);
    assert.throws(() => parseIdeasCsr(copy));
  }
});

// Public Viewer responses include the URN, unlike the short request catalogId.
const common = { schema_version: 'ddk-search-graph-v2', catalog: 'urn:refspec:catalog:public', more: false, unread: false };
const start = { dataset: 'agency-projection', key: ['EPA'] };
const target = { dataset: 'agency-registry-organizations', key: ['urn:ref:federal-register-agency:145'] };
const local = {
  edgeId: 'urn:refspec:rel:agency-projection:org:local:agency-registry-organizations', direction: 'out',
  target: { ...target, external: false }, weight: 1, startYear: null, endYear: null,
  edgeState: { current: true, asserted: true, conflict: false, quarantined: false },
};
const external = {
  edgeId: 'urn:refspec:rel:agency-projection:source_value:spicygov:agency-stats', direction: 'out',
  target: { dataset: 'agency-stats', key: ['EPA'], external: true, externalCatalog: 'spicygov' },
};
const paths = { ...common, start, target, paths: [{ hops: [local], score: 1 }] };
const neighbors = { ...common, node: start, neighbors: [local, external], more: true, nextCursor: 'g0:2' };
const reply = (data: unknown): LiveGraphOptions => ({ fetchImpl: async () => Response.json(data) });

test('POST paths and neighbors use exact Viewer fields and preserve composite keys, filters and pagination', async () => {
  const requests: unknown[] = [];
  const mock = (data: unknown): LiveGraphOptions => ({
    baseUrl: 'https://ddk.spicygov.ai/',
    fetchImpl: async (url, init) => {
      requests.push([String(url), init?.method, init?.redirect, init?.signal instanceof AbortSignal, JSON.parse(String(init?.body))]);
      return Response.json(data);
    },
  });
  const req: LiveGraphPathsRequest = {
    start, target, targetDataset: target.dataset, maxHops: 6, minHops: 1,
    direction: 'out', currentOnly: false, asOfYear: null, limit: 1, edgeIds: [local.edgeId],
  };
  assert.deepEqual(await liveGraphPaths(req, mock(paths)), paths.paths);
  const byDataset = { start, targetDataset: target.dataset, maxHops: 2, minHops: 2, asOfYear: 2024 };
  const two = [{ hops: [{ ...local, target: { dataset: 'agency-anchors', key: ['EPA'], external: false } }, local] }];
  assert.deepEqual(await liveGraphPaths(byDataset, mock({ ...common, start, paths: two })), two);
  const node = { dataset: 'cfr-parts', key: [40, '112'] };
  const near = { node, cursor: 'g0:1', direction: 'both' as const, limit: 2 };
  const displayed = { ...near, node: { ...node, label: 'Only for display' }, privateNote: 'Local only' };
  const result = await liveGraphNeighbors(displayed, mock({ ...neighbors, node, unread: true, note: 'Partial results' }));
  assert.deepEqual(result, { node, neighbors: [local, external], more: true, unread: true, note: 'Partial results', nextCursor: 'g0:2' });
  const post = (action: string, body: object) => [
    'https://ddk.spicygov.ai/api/graph', 'POST', 'error', true, { ...body, catalogId: 'refspec', action },
  ];
  assert.deepEqual(requests, [post('paths', req), post('paths', byDataset), post('neighbors', near)]);
});

test('self paths compare trimmed dataset names and exact keys', async () => {
  const padded = { ...start, dataset: '  agency-projection\t' };
  const self = [{ hops: [], score: 0 }];
  const response = { ...common, start, target: start, paths: self };
  assert.deepEqual(await liveGraphPaths({ start, target: padded }, reply(response)), self);
  assert.deepEqual(await liveGraphPaths({ start: padded, target: start }, reply(response)), self);
  const other = { ...padded, key: ['EPA '] };
  assert.equal(await liveGraphPaths({ start, target: other }, reply({ ...response, target: other })), null);
});

test('valid empty results remain distinct from interrupted, withheld, or malformed responses', async () => {
  assert.deepEqual(await liveGraphPaths({ start }, reply({ ...common, start, paths: [] })), []);
  const same = { start, target: start };
  const self = [{ hops: [], score: 0 }];
  assert.deepEqual(await liveGraphPaths(same, reply({ ...common, ...same, paths: self })), self);
  const empty = { ...common, node: start, neighbors: [], nextCursor: null };
  assert.deepEqual((await liveGraphNeighbors({ node: start, cursor: null }, reply(empty)))?.neighbors, []);
  for (const change of [
    { schema_version: 'old' }, { catalog: 'another' }, { more: 1 }, { unread: null }, { filteredWithheld: '1' },
  ]) {
    assert.equal(await liveGraphPaths({ start, target }, reply({ ...paths, ...change })), null);
    assert.equal(await liveGraphNeighbors({ node: start }, reply({ ...neighbors, ...change })), null);
  }
  for (const data of [
    { ...paths, unread: true }, { ...paths, start: target }, { ...paths, target: start },
    { ...paths, paths: [], filteredWithheld: 1 }, { ...paths, paths: [{ hops: [] }] },
    { ...paths, paths: [{ hops: [external] }] }, { ...paths, paths: [{ hops: [local], score: '1' }] },
    { ...paths, paths: [{ hops: [local, local] }] },
  ]) assert.equal(await liveGraphPaths({ start, target, maxHops: 1 }, reply(data)), null);
  for (const change of [{ node: target }, { nextCursor: 1 }, { neighbors: null }]) {
    assert.equal(await liveGraphNeighbors({ node: start }, reply({ ...neighbors, ...change })), null);
  }
  for (const change of [
    { target: {} }, { target: { ...local.target, key: [] } }, { target: { ...local.target, key: [1.5] } },
    { target: { ...local.target, external: 'no' } }, { direction: 'reverse' }, { edgeId: '' }, { weight: 'a' },
    { edgeState: [] }, { endYear: '2025' },
  ]) {
    const bad = { ...local, ...change };
    assert.equal(await liveGraphPaths({ start, target }, reply({ ...paths, paths: [...paths.paths, { hops: [bad] }] })), null);
    assert.equal(await liveGraphNeighbors({ node: start }, reply({ ...neighbors, neighbors: [local, bad] })), null);
  }
});

test('invalid requests, disabled clients, untrusted hosts and pre-aborted signals never send a request', async () => {
  let calls = 0;
  const fetchImpl = async () => { calls++; return Response.json(paths); };
  for (const change of [
    { start: { dataset: 'x', key: [] } }, { start: { dataset: ' ', key: [1] } }, { maxHops: 7 },
    { minHops: 2, target }, { edgeIds: [''] }, { limit: 0 }, { target, targetDataset: 'other' },
    { asOfYear: 10000 }, { direction: 'invalid' },
  ]) assert.equal(await liveGraphPaths({ start, ...change } as LiveGraphPathsRequest, { fetchImpl }), null);
  for (const options of [
    { enabled: false }, { baseUrl: 'https://ddk.spicygov.ai.example.net' }, { baseUrl: 'https://a@ddk.spicygov.ai' },
    { signal: AbortSignal.abort() }, { timeoutMs: 0 },
  ]) assert.equal(await liveGraphNeighbors({ node: start }, { ...options, fetchImpl }), null);
  assert.equal(calls, 0);
});

test('offline, 409, server, redirect, oversized, and JSON errors all fall back', async () => {
  for (const fetchImpl of [
    async () => { throw new TypeError('offline'); },
    ...[302, 409, 503].map(status => async () => Response.json(paths, { status })),
    async () => new Response('{'),
    async () => new Response(' '.repeat(1024 * 1024) + JSON.stringify(paths)),
  ]) {
    assert.equal(await liveGraphPaths({ start, target }, { fetchImpl }), null);
    assert.equal(await liveGraphNeighbors({ node: start }, { fetchImpl }), null);
  }
});

test('deadline and caller abort stop fetching and reading even if the transport ignores its signal', { timeout: 3000 }, async () => {
  const signals: AbortSignal[] = [];
  const stall: typeof fetch = async (_, init) => {
    signals.push(init!.signal!);
    return new Promise<Response>(() => {});
  };
  assert.equal(await liveGraphPaths({ start }, { timeoutMs: 15, fetchImpl: stall }), null);
  const controller = new AbortController();
  const pending = liveGraphNeighbors({ node: start }, { signal: controller.signal, fetchImpl: stall });
  controller.abort();
  assert.equal(await pending, null);
  assert.ok(signals.length === 2 && signals.every(s => s.aborted));
  const stalledBody = async () => new Response(new ReadableStream<Uint8Array>());
  assert.equal(await liveGraphNeighbors({ node: start }, { timeoutMs: 15, fetchImpl: stalledBody }), null);
});

test('LiveGraphPaths only augments eligible pairs and drops aborted, empty and offline results', async (t) => {
  const a = 'regsgov/EPA', b = 'agency/environmental-protection-agency';
  const calls: { signal: AbortSignal; body: unknown }[] = [];
  const shown: unknown[] = [];
  const show = (value: unknown) => shown.push(value);
  let result: typeof paths | null = paths;
  t.mock.method(globalThis, 'fetch', async (_: string, init: RequestInit) => {
    calls.push({ signal: init.signal!, body: JSON.parse(String(init.body)) });
    if (!result) throw new TypeError('offline');
    return Response.json(result);
  });
  for (const kind of ['direct', 'changes', 'inside', 'shared', 'regulations'] as const) {
    assert.equal(watchLivePaths(a, b, kind, show), undefined);
  }
  assert.equal(watchLivePaths('lcsh/sh85018593', b, 'none', show), undefined);
  assert.equal(watchLivePaths(a, 'agency/no-such-office', 'range', show), undefined);
  assert.equal(calls.length, 0);

  const stop = watchLivePaths(a, b, 'none', show)!;
  stop();
  assert.ok(calls[0].signal.aborted);
  assert.deepEqual(calls[0].body, {
    start, target, direction: 'both', maxHops: 4, limit: 3, action: 'paths', catalogId: 'refspec',
  });
  result = null;
  watchLivePaths(a, b, 'range', show);
  result = { ...paths, paths: [] };
  watchLivePaths(a, b, 'none', show);
  await setImmediate();
  assert.deepEqual(shown, []);
  result = paths;
  watchLivePaths(a, b, 'range', show);
  await setImmediate();
  assert.equal(calls.length, 4);
  assert.deepEqual(shown, [paths.paths]);
});

test('live paths omit Census intermediates and retain direct links to Census records', async (t) => {
  const a = 'regsgov/EPA', b = 'agency/environmental-protection-agency';
  const county = { ...local, target: { dataset: 'us-counties', key: ['51059'], external: false } };
  let result = {
    ...paths,
    paths: [{ hops: [county, local], score: 1 }, ...paths.paths],
  };
  t.mock.method(globalThis, 'fetch', async () => Response.json(result));
  const shown: unknown[] = [];
  const show = (found: unknown) => shown.push(found);
  watchLivePaths(a, b, 'none', show);
  await setImmediate();
  assert.deepEqual(shown, [paths.paths]);

  result = { ...paths, target: county.target, paths: [{ hops: [county], score: 1 }] };
  watchLivePaths(a, 'us-county/51059', 'none', show);
  await setImmediate();
  assert.deepEqual(shown, [paths.paths, result.paths]);
});

test('a status keeps an unread or filtered reply apart from a failed one, and the old reader still drops both', async () => {
  const req = { start, target, maxHops: 1 };
  const read = { paths: paths.paths, unread: false, filteredWithheld: 0 };
  const none = { ...read, paths: [] };
  const answers: [change: object, status: object, old: unknown][] = [
    [{}, read, paths.paths],
    [{ paths: [] }, none, []],
    [{ unread: true }, { ...read, unread: true }, null],
    [{ unread: true, paths: [], note: 'Partial results' }, { ...none, unread: true, note: 'Partial results' }, null],
    [{ paths: [], filteredWithheld: 2 }, { ...none, filteredWithheld: 2 }, null],
    [{ filteredWithheld: 2 }, { ...read, filteredWithheld: 2 }, paths.paths],
    [{ unread: true, paths: [], filteredWithheld: 2 }, { ...none, unread: true, filteredWithheld: 2 }, null],
  ];
  for (const [change, status, old] of answers) {
    assert.deepEqual(await liveGraphPathsWithStatus(req, reply({ ...paths, ...change })), status);
    assert.deepEqual(await liveGraphPaths(req, reply({ ...paths, ...change })), old);
  }
  // Nothing well-formed came back, so there is no status to report. Being unread excuses no broken reply.
  const failures: LiveGraphOptions[] = [
    { fetchImpl: async () => { throw new TypeError('offline'); } },
    ...[302, 409, 503].map((status) => ({ fetchImpl: async () => Response.json({ ...paths, unread: true }, { status }) })),
    { fetchImpl: async () => new Response('{') },
    { fetchImpl: async () => new Promise<Response>(() => {}), timeoutMs: 15 },
    { ...reply({ ...paths, unread: true }), enabled: false },
    ...[
      { unread: null }, { unread: true, schema_version: 'old' }, { unread: true, start: target }, { unread: true, paths: null },
      { unread: true, paths: [{ hops: [external] }] }, { unread: true, filteredWithheld: 0 }, { filteredWithheld: '2' }, { note: '' },
    ].map((change) => reply({ ...paths, ...change })),
  ];
  for (const options of failures) {
    assert.equal(await liveGraphPathsWithStatus(req, options), null);
    assert.equal(await liveGraphPaths(req, options), null);
  }
  assert.equal(await liveGraphPathsWithStatus({ start, maxHops: 7 }, reply({ ...paths, unread: true })), null);
});

test('a live search that stopped early or held links back says so instead of showing nothing', async (t) => {
  const early = 'The live catalog search stopped before it had checked every route.';
  const held = 'The live catalog search held back 2 links under its filter.';
  const unproven = 'That no route is shown here does not prove that none exists.';
  const more = 'Other routes may exist, some of them shorter.';
  const status = (change: Partial<LiveGraphPathsStatus>) => ({ paths: [], unread: false, filteredWithheld: 0, ...change });
  assert.equal(liveNote(status({})), undefined);
  assert.equal(liveNote(status({ paths: [{ hops: [] }] })), undefined);
  assert.equal(liveNote(status({ unread: true })), `${early} ${unproven}`);
  assert.equal(liveNote(status({ filteredWithheld: 2 })), `${held} ${unproven}`);
  assert.equal(liveNote(status({ unread: true, filteredWithheld: 1 })),
    `The live catalog search stopped before it had checked every route and held back 1 link under its filter. ${unproven}`);

  const a = 'regsgov/EPA', b = 'agency/environmental-protection-agency';
  let result: object | null = paths;
  t.mock.method(globalThis, 'fetch', async () => {
    if (!result) throw new TypeError('offline');
    return Response.json(result);
  });
  const shown: unknown[] = [];
  const watch = async (next: object | null) => {
    result = next;
    watchLivePaths(a, b, 'none', (found, note) => shown.push([found, note]));
    await setImmediate();
  };
  // A failed search, a broken reply, and a search that read every route and found none all stay silent.
  for (const silent of [null, { ...paths, unread: true, start: target }, { ...paths, paths: [] }]) await watch(silent);
  assert.deepEqual(shown, []);
  await watch({ ...paths, unread: true, paths: [] });
  await watch({ ...paths, paths: [], filteredWithheld: 2 });
  await watch({ ...paths, unread: true });
  await watch({ ...paths, filteredWithheld: 2 });
  await watch(paths);
  assert.deepEqual(shown, [
    [[], `${early} ${unproven}`], [[], `${held} ${unproven}`],
    [paths.paths, `${early} ${more}`], [paths.paths, `${held} ${more}`], [paths.paths, undefined],
  ]);
});
