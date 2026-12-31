import assert from 'node:assert/strict';
import { test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import type { FunctionComponent, VNode } from 'preact';
import { createServer } from 'vite';
import { abroad, MANIFEST_FILE, nearest, start } from './src/data.ts';
import { place } from './src/text.ts';
import { tries } from './src/tries.ts';
import { DATA_BASE } from './src/config.ts';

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
  const head = sorted.map(([w, uses], i) => [w, uses, chunks[i].length, 0]);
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
    format: 3, avgLength: 1, version: 'abroad-fixture',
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
    ['abcd', 4, [0, 1, 2, 3]],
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
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) {
      return Response.json({
        format: 3, avgLength: 3, count: 4, version: 'search-fixture',
        firsts: [0],
        words: [''],
        lists,
        ideas: { at: 'ideas', keyFiles: 1, perFile: 64 },
      });
    }
    if (path.endsWith('/lists.bin')) return new Response(listBytes);
    if (path.endsWith('/len.bin')) return new Response(gz(Uint8Array.of(0x27, 0x11)));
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
  assert.equal(await nearest('abdc'), 'abcd'); // One swap can break two of three adjacent pairs.
  // Single-word law typo on general /search/ (no idea or CFR title hit).
  assert.deepEqual(await tries('obmacare', false), ['obamacare']);
  // Still withheld on /rules/ where only regulation-bearing suggestions count.
  assert.deepEqual(await tries('obmacare', true), []);
  // Multi-word typo on general /search/.
  assert.deepEqual(await tries('food labling', false), ['food labeling']);
  // Multi-word typo still does not run under rules-only question decomposition.
  assert.deepEqual(await tries('food labling', true), []);
  // No single word is picked out of a question.
  assert.deepEqual(await tries('can my dog and my dog', false), []);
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
  t.mock.method(globalThis, 'fetch', async () => Response.json({ format: 3, avgLength: 1, version: 'search-view', lists }));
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
    if (input === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({ format: 3, avgLength: 1, version: 'search-window', lists });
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
  for (const row of [...first, ...next].flat()) assert.equal(rows[row.number][0], row.local);
});

test('Fits shows standalone identifiers and skips years, section numbers, and whole citations', async (t) => {
  const { load: { codeForFits, SearchContents }, renderProps } = await searchFixture(t);
  assert.equal(codeForFits('Fairfax County 51059'), '51059');
  assert.equal(codeForFits('Air pollution (40-112).'), '40-112');
  assert.equal(codeForFits('lookup FY2025 51059 details'), '51059');
  assert.equal(codeForFits('(1615-0047).'), '1615-0047');
  assert.equal(codeForFits('fairfax county'), undefined);
  const fits = (q: string) => findNodes(SearchContents({ ...renderProps, q }), (v) =>
    typeof v.type === 'function' && v.type.name === 'Fits');
  for (const q of ['Civil Rights Act of 1964', '42 USC 1983', 'Executive Order 14110', 'Executive Order 14110.',
    '40 CFR 112', 'section 8 housing', 'OMB 1615-0047']) {
    assert.equal(codeForFits(q), undefined, q);
    assert.equal(fits(q).length, 0, q);
  }
  assert.deepEqual(fits('Fairfax County 51059').map((v) => v.props.value), ['51059']);
});

test('search scope chips precede the idea and link to the unscoped and scoped results', async (t) => {
  const { load, renderProps } = await searchFixture(t);
  const q = 'coffee';
  const found = await load.find(q, 'bogus');
  assert.equal(found.only, '');
  const view = load.SearchContents({ ...renderProps, q, found });
  const [nav, idea] = findNodes(view, (v) => v.type === 'nav' || (typeof v.type === 'function' && v.type.name === 'IdeaView'));
  assert.equal(nav.props['aria-label'], 'Search scope');
  assert.ok(idea);
  const links = (node: unknown) => findNodes(node, (v) => v.type === 'a').map((v) => [textOf(v), v.props.href, v.props['aria-current']]);
  assert.deepEqual(links(nav), [
    ['All 4 lists', '/search/?q=coffee', 'true'],
    ['U.S. Civic Core', '/search/?q=coffee&in=civic-core', undefined],
    ['Library of Congress 1', '/search/?q=coffee&in=lcsh', undefined],
    ['CFR parts 1', '/search/?q=coffee&in=cfr', undefined],
  ]);
  const [boosted] = findNodes(view, (v) => v.props.inside === true);
  assert.equal(boosted.key, q);
  assert.deepEqual(boosted.props.rest, [5]);
  const order = (node: unknown) => findNodes(node, (v) =>
    v.type === 'section' || (typeof v.type === 'function' && v.type.name === 'IdeaView'))
    .map(({ type }) => typeof type === 'function' ? type.name : type);
  assert.deepEqual(order(view), ['section', 'section', 'IdeaView']);
  const withRules = load.SearchContents({ ...renderProps, q, found: { ...found, idea: { ...found.idea!, r: 1 } } });
  assert.deepEqual(order(withRules), ['IdeaView', 'section', 'section']);

  const miss = await load.find('about coffee', 'civic-core');
  // The question policy does not offer individual words from unmatched phrases.
  assert.deepEqual(miss.words, []);
  const scoped = load.SearchContents({ ...renderProps, q: 'about coffee', found: miss });
  const [scopeNav] = findNodes(scoped, (v) => v.type === 'nav');
  assert.deepEqual(links(scopeNav).slice(0, 2), [
    ['All 4 lists', '/search/?q=about%20coffee', undefined],
    ['U.S. Civic Core', '/search/?q=about%20coffee&in=civic-core', 'true'],
  ]);
  const [empty] = findNodes(scoped, (v) => v.props.class === 'note stop');
  assert.match(textOf(empty), /No U\.S\. Civic Core record has every word of “about coffee”/);
  assert.deepEqual(links(empty), [['Search every list', '/search/?q=about%20coffee', undefined]]);
  const phrase = await load.find('show coffee plants', 'civic-core');
  // It names a library heading and no regulation, agency or law, so it is not worth another search.
  assert.deepEqual(phrase.words, []);
});

test('exact matches keep active headings before retired headings across languages', async (t) => {
  const { load, data, renderProps } = await searchFixture(t);
  const q = 'Mannite';
  const found = await load.find(q, '');
  const view = load.SearchContents({ ...renderProps, q, found });
  const [grouped] = findNodes(view, (v) => typeof v.type === 'function' && v.type.name === 'GroupedMore');
  const rows = await data.titles(grouped.props.numbers as number[]);
  assert.deepEqual(rows.map(({ local, list }) => `${data.manifest.lists[list].slug}/${local}`), [
    'lcsh/active', 'bncf/34785', 'fast-old/1007836', 'bncf/retired',
  ]);
});

test('scoped exact aliases explain the match and empty lists name the scope', async (t) => {
  const { load, data, renderProps } = await searchFixture(t);
  const q = 'coffee plants';
  const found = await load.find(q, 'lcsh');
  const view = load.SearchContents({ ...renderProps, q, found });
  const [matches] = findNodes(view, (v) => typeof v.type === 'function' && v.type.name === 'RecordMatches');
  const rows = (matches.type as FunctionComponent<Record<string, unknown>>)(matches.props);
  const [more] = findNodes(rows, (v) => typeof v.type === 'function' && v.type.name === 'More');
  const [title] = await data.titles(found.exact);
  const line = more.props.line as (row: typeof title) => { note: unknown };
  assert.match(textOf(line(title).note), /“coffee plants” leads here/);

  const miss = 'coffee plants zqvxx';
  const empty = load.SearchContents({ ...renderProps, q: miss, found: await load.find(miss, 'lcsh') });
  assert.match(textOf(empty), /Nothing in this list says “coffee plants zqvxx”/);
});

test('static results settle without a ties request and a law card replaces the empty banner', async (t) => {
  const { load, requests, renderProps } = await searchFixture(t);
  const q = 'clean water act regulations';
  const found = await load.find(q, 'civic-core');
  assert.equal(found.checkCompound, true);
  assert.ok(requests.every((path) => !path.includes('ties-')), requests.join('\n'));
  const pending = load.SearchContents({ ...renderProps, q, found });
  assert.match(textOf(pending), /No U\.S\. Civic Core record has every word/);

  const view = load.SearchContents({ ...renderProps, q, found, compound: {
    anchors: [{ key: 'law/95-217', name: 'Clean Water Act of 1977' }],
    residual: '',
    parts: [{ key: 'cfr/40-136', local: '40-136', name: 'Guidelines for the analysis of pollutants' }],
  } });
  assert.equal(findNodes(view, (v) => v.props.class === 'note stop').length, 0);
  const [card] = findNodes(view, (v) => typeof v.type === 'function' && v.type.name === 'CompoundCard');
  const markup = (card.type as FunctionComponent<Record<string, unknown>>)(card.props);
  assert.match(textOf(markup), /These regulations cite it by name/);
  assert.equal(findNodes(markup, (v) => v.type === 'a')[0].props.href, '/record/?id=law/95-217');
});

test('the result page explains corrected spellings and partial matches', async (t) => {
  const { load, renderProps } = await searchFixture(t);
  const corrected = load.SearchContents({ ...renderProps, q: 'cofee', found: { ...renderProps.found, corrected: 'coffee' } });
  assert.match(textOf(corrected), /Showing results for “coffee”/);
  const [matches] = findNodes(corrected, (v) => typeof v.type === 'function' && v.type.name === 'RecordMatches');
  assert.equal(matches.props.q, 'coffee');
  const q = 'coffee brewing standards';
  const partial = load.SearchContents({ ...renderProps, q, found: { ...renderProps.found, partial: true } });
  assert.match(textOf(partial), /Some results match most of the words in “coffee brewing standards”/);
});

test('FromHouse never emits an empty stop box or nests inside a scoped single-list miss', async (t) => {
  const { load, data } = await searchPage(t);
  const lists = [
    { slug: 'agency', collection: 'agencies', name: 'Agencies' },
    { slug: 'cfr', collection: 'regulations', name: 'CFR parts' },
  ];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ format: 3, avgLength: 1, version: 'house-stop', lists }));
  await data.start();
  const isFromHouse = (v: VNode<Record<string, unknown>>) => typeof v.type === 'function' && v.type.name === 'FromHouse';
  const isStop = (v: VNode<Record<string, unknown>>) => v.props.class === 'note stop';
  const emptyFound = (only: string, words: string[] = []): Parameters<typeof load.SearchContents>[0]['found'] => ({
    only, idea: null, from: null, exact: [], rest: [], exactCollections: [], all: [], inScope: [], sections: null,
    sizes: [[0, 1], [1, 1]], rules: null, words, missing: [], corrected: undefined, partial: false, checkCompound: false,
  });
  const base = { compound: null, hasLive: false, onLive: () => {} };

  const miss = load.SearchContents({ ...base, q: 'zzqx', found: { ...emptyFound(''), missing: ['zzqx'] } });
  const [stop] = findNodes(miss, isStop);
  assert.match(textOf(stop), /Nothing here says “zzqx”\.Check the spelling or try another word\./);

  assert.equal(findNodes(stop, (v) => typeof v.type === 'function' && v.type.name === 'OneThing').length, 1);

  // Unscoped question matching a house object: renders FromHouse, zero stop boxes, zero empty paragraphs.
  const asked = load.SearchContents({ ...base, q: 'is popcorn regulated', found: emptyFound('') });
  assert.equal(findNodes(asked, isFromHouse).length, 1);
  assert.equal(findNodes(asked, isStop).length, 0);
  assert.equal(findNodes(asked, (v) => v.type === 'p' && textOf(v) === '').length, 0);

  // Scoped single-list misses (plain or question): no FromHouse, no nested .note inside .note.stop, no empty <p>.
  for (const q of ['popcorn', 'is popcorn regulated']) {
    const scoped = load.SearchContents({ ...base, q, found: emptyFound('agency') });
    assert.equal(findNodes(scoped, isFromHouse).length, 0, q);
    const stops = findNodes(scoped, isStop);
    assert.equal(stops.length, 1, q);
    assert.equal(findNodes(stops[0], (v) => v.props.class === 'note').length, 0, q);
    assert.equal(findNodes(stops[0], isFromHouse).length, 0, q);
    assert.equal(findNodes(stops[0], (v) => v.type === 'p' && textOf(v) === '').length, 0, q);
    assert.match(textOf(stops[0]), /Nothing in this list says/);
  }

  // Unscoped plain miss matching a house object: FromHouse renders outside .note.stop (both without and with tries).
  const plain = load.SearchContents({ ...base, q: 'popcorn', found: emptyFound('') });
  assert.equal(findNodes(plain, isFromHouse).length, 1);
  assert.equal(findNodes(plain, isStop).length, 0);

  const plainWithTries = load.SearchContents({ ...base, q: 'popcorn', found: emptyFound('', ['pop']) });
  assert.equal(findNodes(plainWithTries, isFromHouse).length, 1);
  const [stopWithTries] = findNodes(plainWithTries, isStop);
  assert.ok(stopWithTries);
  assert.doesNotMatch(textOf(stopWithTries), /Check the spelling/);
  assert.equal(findNodes(stopWithTries, isFromHouse).length, 0);
  assert.equal(findNodes(stopWithTries, (v) => v.props.class === 'note').length, 0);
});

function textOf(node: unknown): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  if (node && typeof node === 'object' && 'props' in node) return textOf((node as VNode).props.children);
  return '';
}

function findNodes(node: unknown, pred: (v: VNode<Record<string, unknown>>) => boolean): VNode<Record<string, unknown>>[] {
  if (Array.isArray(node)) return node.flatMap((child) => findNodes(child, pred));
  if (!node || typeof node !== 'object' || !('props' in node)) return [];
  const vnode = node as VNode<Record<string, unknown>>;
  return [...(pred(vnode) ? [vnode] : []), ...findNodes(vnode.props.children, pred)];
}

async function searchFixture(t: TestContext) {
  const { load, data } = await searchPage(t);
  const lists = [
    { slug: 'lcsh', collection: 'subjects', name: 'Library of Congress' },
    { slug: 'cfr', collection: 'regulations', name: 'CFR parts' },
    { slug: 'fast-old', collection: 'world', name: 'Retired FAST headings' },
    { slug: 'bncf', collection: 'world', name: 'Italian subject headings' },
  ];
  // Put the retired English record first in the exact index.
  const rows = [
    ['1007836', 'Mannite', 2, null, 0, null, 'Retired'],
    ['34785', 'Mannite', 3, null, 0, null, null],
    ['active', 'Mannite', 0, null, 0, null, null],
    ['retired', 'Mannite', 3, null, 0, null, 'Retired'],
    ['coffee', 'Coffee', 0, null, 0, null, null],
    ['21-999', 'Standards for brewing coffee', 1, null, 0, null, null],
    ['about-coffee', 'About coffee', 0, null, 0, null, null],
  ] as const;
  const keys: [string, number][] = [
    ['=mannite', 0], ['=mannite', 1], ['=mannite', 2], ['=mannite', 3], ['=coffee', 4], ['=coffee plants', 4], ['=about coffee', 6],
  ];
  const wordFile = packWordFile([['about', 4, [6]], ['coffee', 4, [4, 5]], ['mannite', 4, [0, 1, 2, 3]]]);
  const encode = (value: unknown) => gz(new TextEncoder().encode(JSON.stringify(value)));
  const requests: string[] = [];
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    requests.push(path);
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({
      format: 3, avgLength: 2, count: rows.length, version: 'search-ui', lists, words: [''], ties: 'ties-fixture', ideas: { at: 'ideas', keyFiles: 1, perFile: 64 },
    });
    if (path.endsWith('/lists.bin')) return new Response(gz(Uint8Array.from(rows.map((row) => row[2]))));
    if (path.endsWith('/len.bin')) return new Response(gz(Uint8Array.of(0x11, 0x11, 0x51, 0x02)));
    if (path.endsWith('/t/0.bin')) return new Response(encode(rows));
    if (path.endsWith('/w/0.bin')) return new Response(wordFile);
    if (path.endsWith('/ideas/k/0.bin')) return new Response(packKeyFile([['=coffee', 0]]));
    if (path.endsWith('/ideas/0.bin')) return new Response(encode([{ k: 'lcsh/coffee', n: 'Coffee', m: [] }]));
    const bucket = path.match(/\/k\/(\d+)\.bin$/);
    if (bucket) return new Response(packKeyFile(keys.filter(([key]) => place(key)[0] % 2048 === Number(bucket[1]))));
    throw new Error(`Unexpected fetch: ${path}`);
  });
  await data.start();
  const renderProps = { found: await load.find('coffee', 'civic-core'), compound: null, hasLive: false, onLive: () => {} };
  return { load, data, requests, renderProps };
}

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
