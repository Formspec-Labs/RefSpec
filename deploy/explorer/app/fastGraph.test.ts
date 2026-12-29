import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  liveGraphNeighbors, liveGraphPaths, parseIdeasCsr,
  type LiveGraphOptions, type LiveGraphPathsRequest,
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

test('one-way links keep their forward kind and via when the smaller frontier walks backwards', () => {
  // 0 -> {1,2}, 1 -> 3 (derived), 2 -> 4 -> 3. Node 3 has no outgoing links.
  const bytes = Buffer.alloc(28 + (7 + 5 * 2) * 4);
  full.copy(bytes, 0, 0, 28);
  bytes.writeUInt32LE(5, 16);
  [0, 2, 3, 4, 4, 5, 5, 1, 2, 3, 4, 3, 0, 2, 13, 0, 1].forEach((v, i) => bytes.writeUInt32LE(v, 28 + i * 4));
  const graph = parseIdeasCsr(Uint8Array.from(Buffer.concat([bytes, full.subarray(136)])).buffer);
  assert.deepEqual(graph.shortestPath(0, 3)?.at(-1),
    { index: 3, key: 'd', name: 'Chocolate', kind: 'v', derived: true, via: 'Café' });
  assert.equal(graph.shortestPath(3, 0), null);
  assert.deepEqual(graph.distancesTo(0), Int16Array.of(0, -1, -1, -1, -1, -1));
  assert.deepEqual(graph.distancesTo(3, { allowDerived: false }), Int16Array.of(3, -1, 2, 0, 1, -1));
  assert.deepEqual(graph.suggestReachablePair(4, 1, 1), [4, 3, 1]);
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
