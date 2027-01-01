import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gunzipSync, gzipSync } from 'node:zlib';
import { createServer } from 'vite';
import { DATA_BASE } from './config.ts';
import { citedRecords, MANIFEST_FILE, search, start } from './data.ts';
import { forms, place, stem, titled, tokens, withoutCitations } from './text.ts';

const range = (n: number, from = 0) => Array.from({ length: n }, (_, i) => from + i);
const gz = (value: Uint8Array | string) => new Response(Uint8Array.from(gzipSync(value)));

// Format 3 with one dictionary. Every gap here fits in a single varint byte.
async function index(t: TestContext, postings: Record<string, number[]>, keys: Record<string, number> = {}) {
  const body: number[] = [];
  const head = Buffer.from(JSON.stringify(Object.entries(postings).sort().map(([word, ids]) => {
    ids.forEach((id, i) => {
      const gap = id - (ids[i - 1] ?? 0);
      assert.ok(gap >= 0 && gap < 128);
      body.push(gap);
    });
    return [word, ids.length, ids.length];
  })));
  const size = Buffer.alloc(4);
  size.writeUInt32LE(head.length);
  const buckets = Object.entries(keys).map(([key, id]) => [...place(key), id]).sort((a, b) => a[0] - b[0]);
  const requested: string[] = [];
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    if (path === DATA_BASE + MANIFEST_FILE) return Response.json({
      format: 3, version: 'test', count: 1000, avgLength: 3, words: [''], lists: [],
    });
    assert.ok(path.startsWith(DATA_BASE + 'test/'), path);
    const file = path.slice(DATA_BASE.length + 5, -4);
    requested.push(file);
    if (file === 'w/0') return gz(Buffer.concat([size, head, Buffer.from(body)]));
    if (file === 'len') return gz(new Uint8Array(500).fill(0x33));
    if (file === 't/0') return gz(JSON.stringify(range(128).map((i) => [String(i), 'Title', 0])));
    if (file.startsWith('k/')) {
      const rows = buckets.filter(([hash]) => hash % 2048 === Number(file.slice(2)));
      return gz(new Uint8Array(new Uint32Array(rows.flat()).buffer));
    }
    throw Error('Unexpected file ' + file);
  });
  await start();
  return requested;
}

test('embedded citations lead, even when the exact record lacks the surrounding words', async (t) => {
  await index(t, { medicare: [7], advantage: [7], prior: [7], authorization: [7], snap: [8], work: [8], requirements: [8] }, {
    'cfr/42-422': 0, 'cfr/16-312': 1, 'usc/7-2012': 2, 'law/111-148': 3, 'eo/12866': 4, 'omb-form/0579-0146': 5,
    'cfr/41-201-1': 6, 'cfr/41-201': 9,
  });
  const queries = [
    'Medicare Advantage prior authorization 42 CFR 422',
    'COPPA FTC children privacy 16 CFR 312',
    'SNAP work requirements 7 U.S.C. 2012',
  ];
  for (const [id, query] of queries.entries()) {
    const result = await search(query);
    assert.deepEqual(result.exact, [id]);
    assert.equal(result.all[0], id);
    assert.deepEqual(result.missing, id === 1 ? ['coppa', 'ftc', 'children', 'privacy'] : []);
  }
  const mixed = 'Medicare 42 CFR 422.101(b) Advantage, 7 U.S.C. 2012(u) prior authorization 42 CFR 422';
  assert.deepEqual((await search(mixed)).all, [0, 2, 7]);
  assert.deepEqual(tokens(withoutCitations(mixed)), ['medicare', 'advantage', 'prior', 'authorization']);
  const many = 'Read Public Law 111-148, § 1301 and Executive Order 12,866 with OMB Control No. 0579-0146 and EO 12866';
  assert.deepEqual((await citedRecords(many)).numbers, [3, 4, 5]);
  assert.deepEqual((await search(many)).exact, [3, 4, 5]);
  assert.deepEqual((await search('41 CFR 201-1 and 7 USC 2012-2014')).all, [6, 2]);
  assert.deepEqual((await search('0579-0146')).all, [5]);
  assert.deepEqual((await search('survey years 0579-0146')).exact, []);
  assert.deepEqual((await search('42 U.S.C. (1988)')).all, []);
  assert.deepEqual((await search('99 CFR 999')).all, []);
  assert.deepEqual(await citedRecords('71 Stat. 4', true), { numbers: [], ambiguous: true });
});

test('stop words drop out of phrases but a single word can be an exact name or code', async (t) => {
  const files = await index(t, { the: [3], of: [3], and: [3], safety: [1, 2], food: [1, 3] },
    { '=the': 3, '=food and safety': 4, '=who': 5, '=or': 6, '=in': 7 });
  for (const q of ['of the and', 'the and the', 'how do I']) assert.deepEqual((await search(q)).all, []);
  assert.deepEqual(files, []);
  assert.deepEqual((await search('the')).exact, [3]);
  assert.deepEqual((await search('of')).all, [3]);
  assert.deepEqual((await search('WHO')).exact, [5]);
  assert.deepEqual((await search('OR')).exact, [6]);
  assert.deepEqual((await search('IN')).exact, [7]);
  assert.deepEqual(await search('what is the safety of food'), { exact: [], all: [1], missing: [] });
  assert.deepEqual((await search('food and safety')).all, [4, 1]);
  assert.deepEqual((await search('food and saf')).all, [1]);
});

test('strict then quorum then soft matches, ranked by field score and coverage without duplicates', async (t) => {
  await index(t, {
    apple: [0, 1, 2, 3, 4], plum: [0, 1, 2, 3], pear: [0, 1, 3], peach: [0, 1], quince: [0, 5], mango: [0, 6],
  });
  const result = await search('apple plum pear peach quince mango');
  assert.deepEqual(result.all, [0, 1, 3, 2]);
  assert.equal(result.partial, true);
  assert.equal(result.soft, true);
  assert.deepEqual(result.exact, []);
});

test('coverage breaks a close BM25F contest while a much rarer pair still wins', async (t) => {
  // Before coverage, two df=2 words beat three df=18 words by 0.0203.
  // The extra 1/6 of the query reverses those two, but cannot beat two df=1 words.
  await index(t, {
    red: [0, 3], blue: [0, 4], gold: [2], silver: [2],
    north: [1, ...range(17, 5)], south: [1, ...range(17, 22)], east: [1, ...range(17, 39)], west: [60],
  });
  assert.deepEqual((await search('red blue north south east west')).all, [1, 0]);
  assert.deepEqual((await search('gold silver north south east west')).all, [2, 1]);
});

test('the fallback starts below ten hits, including results already supplied by quorum', async (t) => {
  await index(t, { fig: range(11), lime: range(11), cherry: range(10), melon: range(9), peach: [0] });
  const ten = await search('fig lime cherry peach');
  assert.deepEqual(ten.all, range(10));
  assert.equal(ten.partial, true);
  assert.equal(ten.soft, undefined);
  assert.deepEqual((await search('fig lime melon peach')).all, range(11));
  const strict = await search('fig lime cherry');
  assert.equal(strict.all.length, 10);
  assert.equal(strict.partial, undefined);
});

test('only the six rarest lists seed candidates, but any content term can corroborate them', async (t) => {
  const files = await index(t, {
    ordinary: range(95), seventh: [0, 1], pearl: [2], ruby: [3], jade: [4], gold: [5], silver: [6], amber: [7],
  });
  const result = await search('ordinary seventh amber silver jade gold ruby pearl');
  assert.deepEqual(result.all, range(6, 2));
  assert.equal(result.partial, true);
  assert.deepEqual(files.filter((f) => !f.startsWith('k/')), ['w/0', 'len']);
});

test('only one very rare seed may stand alone and the fallback returns at most one ranked page', async (t) => {
  await index(t, {
    ordinary: range(95), scarce: range(10, 100), unique: [110], additional: [111],
    amber: range(75), jade: range(75), quartz: [80], opal: [81],
  });
  assert.deepEqual((await search('unique ordinary')).all, [110]);
  assert.deepEqual((await search('ordinary scarce')).all, []);
  assert.deepEqual((await search('ordinary unique additional')).all, []);
  assert.deepEqual((await search('amber jade quartz opal')).all, range(60));
  for (const q of ['zqxvj', 'ordinary qxzv', 'unique qxzv', 'unique qxzv qzvx', 'ordinary amber zqxvj',
    'ordinary xxyyz qqvxx zqxvj', 'unique xxyyz qqvxx zqxvj', 'unique ordinary qqvxx zqxvj',
    'ordinary amber qqvxx zqxvj', 'unique uniques quartz opal', 'unique 4 quartz opal']) {
    const result = await search(q);
    assert.deepEqual(result.all, [], q);
    assert.ok(!result.partial && !result.corrected, q);
  }
});

test('an -es plural cannot corroborate its singular even when other rare seeds exist', async (t) => {
  await index(t, {
    tax: range(10), branch: range(10), veto: range(10),
    buses: range(10), gases: range(10), viruses: range(10), statuses: range(10),
    censuses: range(10), surpluses: range(10), irises: range(10), taxes: range(10),
    maple: [10], cedar: [11],
  });
  const pairs: [string, string][] = [
    ['tax', 'taxes'], ['taxe', 'taxes'], ['tax', 'taxe'], ['branch', 'branches'],
    ['veto', 'vetoes'], ['veto', 'vetos'], ['bus', 'buses'], ['gas', 'gases'],
    ['virus', 'viruses'], ['status', 'statuses'], ['census', 'censuses'],
    ['surplus', 'surpluses'], ['iris', 'irises'],
  ];
  for (const [a, b] of pairs) {
    for (const pair of [`${a} ${b}`, `${b} ${a}`]) {
      assert.deepEqual((await search(pair + ' zqxvj yxxqz')).all, [], pair);
      assert.deepEqual((await search(pair + ' maple cedar')).all, [], pair);
    }
  }
});

test('merging overlapping form families keeps the union of postings regardless of query order', async (t) => {
  await index(t, {
    veto: [1], vetoes: [0],
    bus: [5], buse: [6],
    maple: [0, 2, 5, 6], cedar: [3],
    ordinary: range(95, 10), common: range(95, 10),
    heroes: [4],
  });
  for (const q of ['veto vetos maple cedar', 'vetos veto maple cedar']) {
    assert.deepEqual((await search(q)).all, [0], q);
  }
  for (const q of ['veto vetos zqxvj yxxqz', 'vetos veto zqxvj yxxqz']) {
    assert.deepEqual((await search(q)).all, [], q);
  }
  for (const q of ['bus buses maple cedar', 'buses bus maple cedar']) {
    assert.deepEqual((await search(q)).all, [5, 6], q);
  }
  for (const q of ['hero heros ordinary common', 'heros hero ordinary common']) {
    assert.deepEqual((await search(q)).all, [4], q);
  }
});

test('quorum merges overlapping plural families and non-OMB year ranges fall back lexically', async (t) => {
  await index(t, {
    tax: [0, 1], taxe: [0, 1], taxes: [0, 1],
    veto: [2, 3], vetos: [2, 3], vetoes: [2, 3],
    bus: [4, 5], buse: [4, 5], buses: [4, 5],
    maple: [9],
    '1939': [7, 8], '1945': [8],
  });
  assert.deepEqual((await search('tax taxe taxes zqxvj')).all, []);
  assert.deepEqual((await search('veto vetos vetoes zqxvj')).all, []);
  assert.deepEqual((await search('the bus buses maple')).all, []);
  assert.deepEqual((await search('1939-1945')).all, [8]);
});

// Frozen strict check from before the compound matcher shared its per-word predicate.
function previousTitled(text: string, title: string) {
  const said = tokens(title);
  const words = new Set(said);
  const stems = new Set(said.map(stem));
  return tokens(text).every((word) => forms(word).some((form) => words.has(form)) || (stem(word) !== null && stems.has(stem(word))));
}

test('strict title callers keep the same answers for real titles and mutations', () => {
  const names = ['Medicare Advantage program', "Children’s Online Privacy Protection Rule", 'Oil pollution prevention'];
  const folder = process.env.EXPLORER_DATA ?? 'site-data';
  const file = join(folder, MANIFEST_FILE);
  if (existsSync(file)) {
    const { version, ties } = JSON.parse(readFileSync(file, 'utf8'));
    const { parts } = JSON.parse(gunzipSync(readFileSync(join(folder, version, ties + '.bin'))).toString());
    for (const [, name] of parts) names.push(name);
  }
  for (const name of names) {
    const first = tokens(name)[0];
    for (const query of [name, first + 's', first + 'ed', first + ' zzzqq', 'xy', '']) {
      assert.equal(titled(query, name), previousTitled(query, name), query);
    }
  }
});

test('compound search ranks rare title overlap within the named agency and ignores citation numbers', async (t) => {
  const server = await createServer({
    root: fileURLToPath(new URL('../', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const data = await server.ssrLoadModule('/src/data.ts') as typeof import('./data.ts');
  const { compoundSearch } = await server.ssrLoadModule('/src/compound.ts') as typeof import('./compound.ts');
  const parts = [
    ['16-313', 'Privacy of consumer financial information', [0], []],
    ['16-312', "Children's Online Privacy Protection Rule (Coppa Rule)", [0], []],
    ['16-999', 'Children and COPPA privacy', [1], []],
    ...range(40).map((n) => [String(n), 'Consumer information requirements', [0], []]),
  ];
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    if (path === DATA_BASE + MANIFEST_FILE) return Response.json({ version: 'test', lists: [], ties: 'ties' });
    assert.equal(path, DATA_BASE + 'test/ties.bin');
    return gz(JSON.stringify({
      things: [['agency/ftc', 'Federal Trade Commission', 'FTC'], ['agency/other', 'Other'], ['fr-topic/privacy', 'Privacy']],
      parts, up: [], wide: [2],
    }));
  });
  await data.start();
  const result = await compoundSearch('COPPA FTC children privacy safeguards 16 CFR 312');
  assert.deepEqual(result?.parts.map(({ local }) => local), ['16-312', '16-313']);
  assert.equal(result?.residual, 'coppa children privacy safeguards');
  assert.match(result?.parts[0].via ?? '', /privacy/);
  assert.equal(await compoundSearch('FTC consumer xyzzy 16 CFR 312'), null);
  assert.equal(await compoundSearch('FTC zzzqq 16 CFR 312'), null);
  assert.equal(await compoundSearch('privacy safeguards'), null);
  assert.equal(await compoundSearch('16 CFR 312'), null);
});
