import assert from 'node:assert/strict';
import { test } from 'node:test';
import { gzipSync } from 'node:zlib';
import { connect, ties } from './src/connect.ts';
import { MANIFEST_FILE, start, type Item, type Neighbor } from './src/data.ts';
import { place } from './src/text.ts';

test('raw geography edges cannot connect unrelated agencies or regulations', async (t) => {
  const lists = ['agency', 'cfr', 'us-county', 'us-state', 'county', 'fr-topic'].map((slug) => ({ slug }));
  const places: Neighbor[] = [
    [2, '51059', 'Fairfax County', '51059'],
    [3, '51', 'Virginia', '51'],
    [4, '51059', 'Fairfax County history', '51059'],
  ];
  const items: Item[] = [
    { l: 0, k: 'first', n: 'First agency' }, { l: 0, k: 'second', n: 'Second agency' },
    { l: 1, k: '1-1', n: 'First regulation' }, { l: 1, k: '2-2', n: 'Second regulation' },
    ...places.map(([l, k, n]) => ({ l, k, n })),
  ];
  for (const item of items.slice(0, 4)) item.e = [['related', [], places]];
  const buckets = new Map<number, number[][]>();
  for (const [n, item] of items.entries()) {
    const [hash, check] = place(`${lists[item.l].slug}/${item.k}`);
    const bucket = hash % 2048;
    const rows = buckets.get(bucket) ?? [];
    rows.push([hash, check, n]);
    buckets.set(bucket, rows);
  }
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.endsWith(MANIFEST_FILE)) {
      return Response.json({ lists, version: 'fixture', sources: [], firsts: [0], ties: 'ties' });
    }
    const block = /\/k\/(\d+)\.bin$/.exec(url);
    if (block) {
      const rows = buckets.get(Number(block[1])) ?? [];
      return new Response(new Uint8Array(gzipSync(Buffer.from(Uint32Array.from(
        rows.sort((a, b) => a[0] - b[0]).flat(),
      ).buffer))));
    }
    if (url.endsWith('/d/0.bin')) return new Response(new Uint8Array(gzipSync(JSON.stringify(items))));
    assert.ok(url.endsWith('/ties.bin'), url);
    return new Response(new Uint8Array(gzipSync(JSON.stringify({ things: [], parts: [], up: [], wide: [] }))));
  });
  await start();
  assert.equal((await ties()).wide.size, 0);
  const pairs = [['agency/first', 'agency/second'], ['cfr/1-1', 'cfr/2-2']];
  const found = await Promise.all(pairs.map(async ([a, b]) => (await connect(a, b))?.found.kind));
  assert.deepEqual(found, ['none', 'none']);
  assert.equal((await connect('agency/first', 'us-county/51059'))?.found.kind, 'direct');

  // A shared topic still connects both pairs using the same record edge path.
  for (const item of items.slice(0, 4)) item.e = [['related', [], [[5, 'topic', 'Shared topic', 0]]]];
  await start();
  for (const [a, b] of pairs) {
    assert.deepEqual((await connect(a, b))?.found, { kind: 'shared', ways: [{ chain: [a, 'fr-topic/topic', b] }] });
  }
});
