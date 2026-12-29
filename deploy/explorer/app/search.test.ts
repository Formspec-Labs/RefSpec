import assert from 'node:assert/strict';
import { test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { createServer } from 'vite';
import { abroad, start } from './src/data.ts';
import { place } from './src/text.ts';
import { tries } from './src/tries.ts';

function packVarints(values: number[]): Uint8Array {
  const bytes: number[] = [];
  let prev = 0;
  for (const v of [...values].sort((a, b) => a - b)) {
    let gap = v - prev;
    prev = v;
    while (gap >= 128) {
      bytes.push((gap & 127) | 128);
      gap >>>= 7;
    }
    bytes.push(gap);
  }
  return new Uint8Array(bytes);
}

function gz(bytes: Uint8Array): Uint8Array<ArrayBuffer> {
  return new Uint8Array(gzipSync(bytes));
}

function packWordFile(entries: [word: string, uses: number, docs: number[]][]): Uint8Array<ArrayBuffer> {
  const sorted = [...entries].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const chunks = sorted.map(([, , docs]) => packVarints(docs));
  const head = sorted.map(([w, uses], i) => [w, uses, chunks[i].length]);
  const headBytes = new TextEncoder().encode(JSON.stringify(head));
  const bodyLen = chunks.reduce((sum, c) => sum + c.length, 0);
  const out = new Uint8Array(4 + headBytes.length + bodyLen);
  new DataView(out.buffer).setUint32(0, headBytes.length, true);
  out.set(headBytes, 4);
  let at = 4 + headBytes.length;
  for (const chunk of chunks) {
    out.set(chunk, at);
    at += chunk.length;
  }
  return gz(out);
}

function packKeyFile(rows: [key: string, doc: number][]): Uint8Array<ArrayBuffer> {
  const packed = rows
    .map(([key, doc]) => [...place(key), doc])
    .sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
  return gz(new Uint8Array(new Uint32Array(packed.flat()).buffer));
}

test('abroad marks only non-English lists and keeps English world lists domestic', async (t) => {
  const slugs = [
    ['nalt', 'world'],
    ['fast-lc', 'world'],
    ['fast-old', 'world'],
    ['wikidata', 'world'],
    ['periodo', 'world'],
    ['agrovoc', 'world'],
    ['aat', 'world'],
    ['homosaurus', 'world'],
    ['ulan', 'world'],
    ['ndl', 'world'],
    ['ndl-name', 'world'],
    ['gnd', 'world'],
    ['rameau', 'world'],
    ['bne', 'world'],
    ['bncf', 'world'],
    ['yso', 'world'],
    ['umthes', 'world'],
    ['law', 'laws'],
  ];
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    version: 'abroad-fixture',
    firsts: [0],
    words: [],
    lists: slugs.map(([slug, collection]) => ({ slug, collection, name: slug, count: 1 })),
    ideas: { at: 'ideas', keyFiles: 1, perFile: 64 },
  }));
  await start();
  const bySlug = new Map(slugs.map(([slug], i) => [slug, i]));
  for (const english of ['nalt', 'fast-lc', 'fast-old', 'wikidata', 'periodo', 'agrovoc', 'aat', 'homosaurus', 'ulan', 'law']) {
    assert.equal(abroad(bySlug.get(english)!), false, english);
  }
  for (const foreign of ['ndl', 'ndl-name', 'gnd', 'rameau', 'bne', 'bncf', 'yso', 'umthes']) {
    assert.equal(abroad(bySlug.get(foreign)!), true, foreign);
  }
});

test('tries repairs single-word agency/law typos, multi-word typos on /search/, and deduplicates repeated words', async (t) => {
  // Doc 0: law/111-148 ("obamacare")
  // Doc 1: cfr/21-101 ("food labeling")
  // Doc 2: fr-topic/pets ("dog")
  // Doc 3: gnd/4029189-3 (foreign only: "kaffee")
  const lists = [
    { slug: 'law', collection: 'laws', name: 'Laws', count: 1 },
    { slug: 'cfr', collection: 'regulations', name: 'CFR parts', count: 1 },
    { slug: 'fr-topic', collection: 'subjects', name: 'Federal Register topics', count: 1 },
    { slug: 'gnd', collection: 'world', name: 'German headings (GND)', count: 1 },
  ];
  const listBytes = gz(new Uint8Array([0, 1, 2, 3]));
  const wordFile = packWordFile([
    ['dog', 20, [2]],
    ['food', 20, [1]],
    ['kaffee', 10, [3]],
    ['labeling', 20, [1]],
    ['obamacare', 20, [0]],
  ]);
  const titleFile = gz(new TextEncoder().encode(JSON.stringify([
    ['111-148', 'Patient Protection and Affordable Care Act', 0, 'Pub. L. 111-148', 1, null, null],
    ['21-101', 'Food Labeling', 1, '21 CFR Part 101', 1, null, null],
    ['pets', 'Dog', 2, null, 1, null, null],
    ['4029189-3', 'Kaffee', 3, null, 1, null, null],
  ])));
  const keyBuckets = new Map<number, [string, number][]>();
  for (const row of [['=obamacare', 0], ['=food labeling', 1], ['=dog', 2]] as [string, number][]) {
    const bucket = place(row[0])[0] % 2048;
    const rows = keyBuckets.get(bucket) ?? [];
    rows.push(row);
    keyBuckets.set(bucket, rows);
  }
  const emptyGz = gz(new Uint8Array(0));
  const ideaKeyFile = packKeyFile([['=dog', 0]]);
  const ideaFile = gz(new TextEncoder().encode(JSON.stringify([
    { k: 'fr-topic/pets', n: 'Dog', m: [], t: [['pets', 'Pets', 1]] },
  ])));
  t.mock.method(globalThis, 'fetch', async (input: string) => {
    const path = String(input);
    if (path === '/data/manifest-2.json') {
      return Response.json({
        version: 'search-fixture',
        firsts: [0],
        words: [''],
        lists,
        ideas: { at: 'ideas', keyFiles: 1, perFile: 64 },
      });
    }
    if (path.endsWith('/lists.bin')) return new Response(listBytes);
    if (path.endsWith('/w/0.bin')) return new Response(wordFile);
    if (path.endsWith('/t/0.bin')) return new Response(titleFile);
    if (path.endsWith('/ideas/k/0.bin')) return new Response(ideaKeyFile);
    if (path.endsWith('/ideas/0.bin')) return new Response(ideaFile);
    const keyMatch = path.match(/\/k\/(\d+)\.bin$/);
    if (keyMatch) {
      return new Response(packKeyFile(keyBuckets.get(Number(keyMatch[1])) ?? []));
    }
    if (path.endsWith('/ideas/kf/0.bin')) return new Response(emptyGz);
    throw new Error(`Unexpected fetch: ${path}`);
  });
  await start();
  // Single-word law typo on general /search/ (no idea or CFR title hit).
  assert.deepEqual(await tries('obmacare', false), ['obamacare']);
  // Still withheld on /rules/ where only regulation-bearing suggestions count.
  assert.deepEqual(await tries('obmacare', true), []);
  // Multi-word typo on general /search/.
  assert.deepEqual(await tries('food labling', false), ['food labeling']);
  // Multi-word typo still does not run under rules-only question decomposition.
  assert.deepEqual(await tries('food labling', true), []);
  // Repeated noun in a failed question is deduplicated.
  assert.deepEqual(await tries('can my dog and my dog', false), ['dog']);
  // Nonsense stays empty.
  assert.deepEqual(await tries('zzqx', false), []);
});

test('default search boosts exact and broader civic matches while keeping all lists accessible', async (t) => {
  const { load, data } = await searchPage(t);
  const lists = [
    { slug: 'lcsh', collection: 'subjects' },
    { slug: 'fr-topic', collection: 'subjects' },
    { slug: 'agrovoc', collection: 'world' },
    { slug: 'cfr', collection: 'regulations' },
    { slug: 'county', collection: 'codes' },
    { slug: 'id', collection: 'ids' },
    { slug: 'gnd', collection: 'world' },
  ];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ version: 'search-view', lists }));
  await data.start();
  const { splitRecords } = load;
  const exact = [0, 1, 2, 3], rest = [6, 4, 5];
  const sections = splitRecords(exact, rest, Uint8Array.from(lists.keys()));
  assert.deepEqual(Object.keys(sections), ['civic', 'library']);
  assert.deepEqual(sections, { civic: { exact: [1, 3], rest: [4, 5] }, library: [0, 2, 6] });
  assert.deepEqual([...sections.civic.exact, ...sections.civic.rest, ...sections.library].sort(), [...exact, ...rest].sort());
});

test('subject search groups labels within each 100-row window and keeps every underlying record', async (t) => {
  const { load, data } = await searchPage(t);
  const lists = [
    { slug: 'lcsh', collection: 'subjects' },
    { slug: 'agrovoc', collection: 'world' },
    { slug: 'mesh', collection: 'subjects' },
  ];
  const rows = Array.from({ length: 104 }, (_, i) => [`r${i}`, `Term ${i}`, i % lists.length, null, 1, null, null]);
  // The first heading and its matches are almost a full window apart.
  rows[0][1] = 'Coffee plants';
  rows[98][1] = 'Coffée plant';
  rows[99][1] = 'Coffee plant';
  rows[100][1] = 'Coffee plant';
  rows[101][1] = 'Coffee plants';
  // Identical labels from the same list alone stay in individual rows.
  rows[1][1] = rows[4][1] = 'Hazelnuts';
  const titleFile = gz(new TextEncoder().encode(JSON.stringify(rows)));
  t.mock.method(globalThis, 'fetch', async (input: string) => {
    if (input === '/data/manifest-2.json') return Response.json({ version: 'search-window', lists });
    if (input.endsWith('/t/0.bin')) return new Response(titleFile);
    throw new Error(`Unexpected fetch: ${input}`);
  });
  await data.start();

  const numbers = rows.map((_, i) => i);
  const first = await load.subjectWindow(numbers, 0);
  const next = await load.subjectWindow(numbers, 100);
  const keys = (groups: typeof first) => groups.flat().map((row) => `${lists[row.list].slug}/${row.local}`);
  assert.deepEqual(keys(first.slice(0, 1)), ['lcsh/r0', 'mesh/r98', 'lcsh/r99']);
  assert.deepEqual(keys(first.slice(1, 5)), ['agrovoc/r1', 'mesh/r2', 'lcsh/r3', 'agrovoc/r4']);
  assert.equal(first.length, 98);
  assert.equal(keys(first.slice(0, 25)).length, 27);
  assert.equal(keys(first).length, 100);
  assert.deepEqual(keys(next.slice(0, 1)), ['agrovoc/r100', 'mesh/r101']);
  assert.deepEqual(new Set(keys([...first, ...next])), new Set(rows.map(([local, , list]) => `${lists[Number(list)].slug}/${local}`)));
  assert.equal(keys([...first, ...next]).length, rows.length);
});

test('Fits takes a standalone code from a longer search and still accepts single codes', async (t) => {
  const { load: { codeForFits } } = await searchPage(t);
  assert.equal(codeForFits('Fairfax County 51059'), '51059');
  assert.equal(codeForFits('OMB 1615-0047'), '1615-0047');
  assert.equal(codeForFits('Air pollution (40-112).'), '40-112');
  assert.equal(codeForFits('lookup FY2025 51059 details'), '51059');
  assert.equal(codeForFits('1615-0047'), '1615-0047');
  assert.equal(codeForFits('fairfax county'), undefined);
});

async function searchPage(t: TestContext) {
  const server = await createServer({
    root: fileURLToPath(new URL('./', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const load = await server.ssrLoadModule('/src/search.tsx') as typeof import('./src/search.tsx');
  const data = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  return { load, data };
}
