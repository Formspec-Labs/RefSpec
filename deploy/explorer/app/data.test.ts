import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { before, test } from 'node:test';
import { gunzipSync, gzipSync } from 'node:zlib';
import { MANIFEST_FILE, additionalHits, fits, search, start, titles, under } from './src/data.ts';
import { fold, forms, place, purpose } from './src/text.ts';
import { COLLECTIONS, GROUPS, QUESTIONS, RIGHTS } from './src/words.ts';
import { DATA_BASE } from './src/config.ts';

const data = process.env.EXPLORER_DATA ?? 'site-data';
const skip = existsSync(join(data, MANIFEST_FILE)) ? false : 'Set EXPLORER_DATA to built data';
const manifest = skip ? null : JSON.parse(readFileSync(join(data, MANIFEST_FILE), 'utf8'));
const file = (name: string) => gunzipSync(readFileSync(join(data, manifest.version, `${name}.bin`)));

before(async () => {
  if (skip) return;
  globalThis.fetch = async (path) => new Response(readFileSync(join(data, String(path).slice(DATA_BASE.length))));
  await start();
});

function record(key: string) {
  const at = place(key);
  for (const n of under(at, Uint8Array.from(file(`k/${at[0] % 2048}`)).buffer)) {
    const part = manifest.firsts.findLastIndex((first: number) => first <= n);
    const item = JSON.parse(file(`d/${part}`).toString())[n - manifest.firsts[part]];
    if (`${manifest.lists[item.l].slug}/${item.k}` === key) return item;
  }
}

test('every suggested record exists', { skip }, () => {
  const keys = ['agency/minerals-management-service', ...QUESTIONS.flatMap((q) => q.try.map(([key]) => key))];
  assert.deepEqual(keys.filter((key) => !record(key)), []);
});

test('the words cover every list, license and kind of link', { skip }, () => {
  const slugs = new Set(manifest.lists.map((l: { slug: string }) => l.slug));
  assert.deepEqual(QUESTIONS.flatMap((q) => q.lists).filter((slug) => !slugs.has(slug)), []);
  const known = COLLECTIONS.map(([id]) => id);
  for (const list of manifest.lists) assert.ok(known.includes(list.collection) && list.rights in RIGHTS, list.slug);
  for (let part = 0; part < manifest.firsts.length; part += 97)
    for (const item of JSON.parse(file(`d/${part}`).toString())) for (const [group] of item.e ?? []) assert.ok(group in GROUPS, group);
});

const pairs = (text: string) => {
  const at = place(text);
  const foreign = text.startsWith('~') && manifest.ideas.foreignKeyFiles;
  return under(at, Uint8Array.from(file(`${manifest.ideas.at}/${foreign ? 'kf' : 'k'}/${at[0] % (foreign || manifest.ideas.keyFiles)}`)).buffer)[0];
};
const idea = (n: number) => JSON.parse(file(`${manifest.ideas.at}/${Math.floor(n / manifest.ideas.perFile)}`).toString())[n % manifest.ideas.perFile];
const named = (name: string) => pairs(`=${fold(name)}`) ?? pairs(`~${fold(name)}`);

test('people find an idea by its everyday, official or foreign name', { skip }, () => {
  const want = { coffee: 'Coffee', 'heart attack': 'Myocardial infarction', bigfoot: 'Sasquatch', 'air pollution': 'Air pollution', コーヒー: 'Coffee', Kaffee: 'Coffee' };
  for (const [name, found] of Object.entries(want)) assert.equal(idea(named(name)!).n, found, name);
  assert.equal(named('MMS'), undefined);
});

test('everything in the house leads to its rule and its idea', { skip }, () => {
  const source = readFileSync(new URL('src/house.tsx', import.meta.url), 'utf8');
  const things = [...source.matchAll(/topic: '([^']+)', lead: '([^']+)'/g)];
  assert.equal(things.length, 18);
  for (const [, topic, lead] of things) {
    const item = record(`fr-topic/${topic}`);
    const parts = item.e.filter(([group]: [string]) => group === 'regulations').flatMap(([, , all]: [string, number[], string[][]]) => all);
    assert.ok(parts.some(([, local]: string[]) => local === lead), `${item.n}: ${lead}`);
    assert.ok(idea(named(item.n)!).r > 0, item.n);
  }
});

test('every step of every path is a link', { skip }, () => {
  const paths: [string, string][][] = JSON.parse(file(`${manifest.ideas.at}/paths`).toString());
  assert.ok(paths.length > 20);
  for (const path of paths)
    path.slice(1).forEach(([to], i) => {
      const from = idea(pairs(path[i][0])!);
      assert.ok([...(from.w ?? []), ...(from.v ?? []), ...(from.s ?? [])].some(([key]) => key === to), `${from.n} to ${to}`);
    });
});

// Independent reader for the published files. Each field resets the delta base.
function literal(word: string, preferred?: Set<number>) {
  const atFile = manifest.words.findLastIndex((head: string) => head <= word);
  if (atFile < 0) return [];
  const block = file(`w/${atFile}`);
  let at = 4 + block.readUInt32LE(0);
  for (const [name, count, primary, secondary = 0] of JSON.parse(block.subarray(4, at).toString())) {
    if (name === word) {
      const out: number[] = [];
      for (const [field, size] of [primary, secondary].entries()) {
        let n = 0;
        const end = at + size;
        while (at < end) {
          let scale = 1;
          do {
            n += (block[at] % 128) * scale;
            scale *= 128;
          } while (block[at++] >= 128);
          out.push(n);
          if (!field) preferred?.add(n);
        }
        assert.equal(at, end);
      }
      assert.equal(new Set(out).size, count, word);
      return out;
    }
    at += primary + secondary;
  }
  return [];
}

test('broad words return both fields and grammatical forms without prefix leakage', { skip }, async () => {
  assert.equal(manifest.format, 3);
  assert.equal(file('len').length, Math.ceil(manifest.count / 2));
  for (const word of ['art', 'cat', 'bee', 'water', 'tax', 'law']) {
    const { exact, all } = await search(word);
    const expected = new Set([...exact, ...forms(word).flatMap((form) => literal(form))]);
    for (const form of forms(word)) {
      const at = place(`~${form}`);
      for (const n of under(at, Uint8Array.from(file(`k/${at[0] % 2048}`)).buffer)) expected.add(n);
    }
    assert.ok(expected.size >= 25);
    assert.deepEqual(all.slice(0, exact.length), exact, word);
    const actual = new Set(all);
    assert.equal(actual.size, all.length);
    assert.deepEqual(all.filter((n) => !expected.has(n)), [], word);
    const omitted = await titles([...expected].filter((n) => !actual.has(n)));
    assert.ok(omitted.every((row) => row.part === 'LCSH subdivision'), word);
  }
  const { all } = await search('water');
  const [late] = await titles([all[300]]);
  const duplicate = { key: `${manifest.lists[late.list].slug}/${late.local}` };
  const other = { key: 'omb-form/0579-0146' };
  assert.deepEqual(await additionalHits([duplicate, other], all), [other]);
  const found = await search('sh85027699');
  assert.equal((await titles(found.exact))[0].local, 'sh85027699');
  assert.ok((await titles((await search('volcano')).exact)).some((t) => t.label === 'Volcanoes'));
});

test('broad words keep the same first 60 as a full sort and retain the tail', { skip }, async () => {
  const lengths = file('len');
  for (const word of ['of', 'act', 'history']) {
    const primary = new Set<number>();
    const hits = new Set(forms(word).flatMap((form) => literal(form, primary)));
    const { exact, all } = await search(word);
    const weight = Math.log((manifest.count + 1) / (hits.size + 0.5));
    const score = (n: number) => {
      const length = (lengths[n >> 1] >> (4 * (n % 2))) & 15;
      const tf = primary.has(n) ? Math.max(2, 4 / (0.4 + 0.6 * length / manifest.avgLength)) : 1;
      return weight * 2.2 * tf / (1.2 + tf) + 0.35 * (1 - n / manifest.count);
    };
    const ranked = all.slice(exact.length).map((n) => ({ n, score: score(n) })).sort((a, b) => b.score - a.score || a.n - b.n);
    assert.deepEqual(all.slice(exact.length, exact.length + 60), ranked.slice(0, 60).map(({ n }) => n), word);
    const seen = new Set(all);
    assert.equal(seen.size, all.length);
    const omitted = [...hits].filter((n) => !seen.has(n));
    assert.ok((await titles(omitted)).every((t) => t.part === 'LCSH subdivision'), word);
    const first = all[0];
    all.length = exact.length = 0;
    const again = await search(word);
    assert.equal(again.all.length, seen.size);
    assert.equal(again.exact[0], first);
  }
});

test('citation results survive plural markers and a year suppresses only a standalone query', { skip }, async () => {
  for (const [q, key] of [['42 U.S.C. §§ 18001-18005', 'usc/42-18001'], ['40 CFR §§ 112.1', 'cfr/40-112'], ['0579-0146', 'omb-form/0579-0146']]) {
    const [first] = await titles((await search(q)).exact);
    assert.ok(first, q);
    assert.equal(`${manifest.lists[first.list].slug}/${first.local}`, key, q);
  }
  assert.deepEqual((await search('42 U.S.C. (1988)')).all, []);
  const longer = await search('42 U.S.C. (1988) civil rights');
  assert.equal(longer.exact.length, 0);
  assert.ok((await titles(longer.all)).some((t) => t.local === '42-1988'));
});

test('foreign labels retain their source and an English name takes precedence', { skip }, async () => {
  const { ideaNamed } = await import('./src/ideas.ts');
  for (const [word, slug] of [['kind', 'gnd'], ['rind', 'gnd'], ['pr', 'ndl'], ['lait', 'yso']]) {
    const hit = await ideaNamed(word);
    if (pairs(`=${fold(word)}`) === undefined) assert.equal(hit?.foreign, slug, word);
    else assert.equal(hit?.foreign, undefined, word);
  }
  assert.equal((await ideaNamed('Coffee'))?.foreign, undefined);
});

test('the reader preserves the passage and resolves citations before ideas with bounded shard requests', { skip }, async (t) => {
  const { readPassage } = await import('./src/passage.ts');
  const { englishNames } = await import('./src/ideas.ts');
  const requests: string[] = [];
  const fetchFile = globalThis.fetch;
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    requests.push(path);
    return fetchFile(path);
  });
  const ranges = Array.from({ length: 40 }, (_, i) => `${1950 + i}-${1990 + i}`).join(', ');
  const years = await readPassage(ranges);
  assert.equal(years.limited, false);
  assert.equal(requests.filter((path) => path.includes(`/${manifest.version}/k/`)).length, 0);
  const afterYears = await readPassage(`${ranges}. OMB Control No. 0579-0146, 42 U.S.C. §§ 18001-18005 and 40 CFR §§ 112.1.`);
  assert.equal(afterYears.limited, false);
  assert.deepEqual(afterYears.pieces.flatMap((p) => p.key ?? []), ['omb-form/0579-0146', 'usc/42-18001', 'cfr/40-112']);
  const text = 'EPA and the Department of Energy cite Pub. L. 111-148, § 1301, 124 Stat. 119, OMB Control No. 0579-0146, 40 CFR 112 and 42 U.S.C. 18001. Drinking water.';
  const { pieces, limited } = await readPassage(text);
  assert.equal(limited, false);
  assert.equal(pieces.map((p) => p.text).join(''), text);
  assert.deepEqual(pieces.flatMap((p) => p.key ?? []), [
    'agency/environmental-protection-agency', 'agency/energy-department', 'law/111-148', 'law/111-148',
    'omb-form/0579-0146', 'cfr/40-112', 'usc/42-18001',
  ]);
  assert.deepEqual(pieces.flatMap((p) => p.idea?.n ?? []), ['Drinking water']);
  requests.length = 0;
  const shared = await readPassage('71 Stat. 4');
  assert.ok(shared.pieces[0].ambiguous && !shared.pieces[0].key);
  assert.equal(requests.length, 0);
  const many = Array.from({ length: 100 }, (_, i) => `Pub. L. 111-${i + 1}`).join('; ');
  assert.equal((await readPassage(many)).limited, true);
  assert.ok(requests.length <= 32 && !requests.some((name) => /\/(kf|d)\//.test(name)));
  requests.length = 0;
  await englishNames();
  assert.equal(requests.length, 0);
});

test('agency addresses agree with the registry and the OMB list exists', { skip }, async () => {
  const { default: agencies } = await import('./agencies.ts');
  for (const [id, slug] of Object.entries(agencies)) assert.equal(record(`agency/${slug}`)?.x.fr, Number(id), slug);
  assert.equal(record('omb-form/0579-0146')?.k, '0579-0146');
});

test('the rebuilt graph solves custom pairs with exact bridges and cached distances', { skip }, async () => {
  const { ideaGraph, ideaIndexOf, ideaSuggest, paths, solveIdeaPath, goalDistances } = await import('./src/ideas.ts');
  const cacao = 'lcsh/sh85018593', cocoa = 'lcsh/sh85027619', chocolate = 'lcsh/sh85024603';
  const before = await ideaIndexOf(cacao);
  const [graph, same] = await Promise.all([ideaGraph(), ideaGraph()]);
  assert.ok(graph && graph === same);
  assert.equal(graph.numNodes, manifest.ideas.count);
  assert.equal(await ideaIndexOf(cacao), before);
  // Each saved puzzle was independently solved by Python's walk().
  for (const puzzle of await paths()) {
    const start = await ideaIndexOf(puzzle[0][0]), end = await ideaIndexOf(puzzle.at(-1)![0]);
    assert.deepEqual(graph.shortestPath(start!, end!)?.map(({ key, name }) => [key, name]), puzzle);
  }
  const plant: [string, string] = ['lcsh/sh85102800', 'Plant products'];
  const last = [chocolate, 'Chocolate', 'Cocoa products'];
  const path = await solveIdeaPath(cacao, chocolate);
  assert.deepEqual(path, [
    [cacao, 'Cacao'], ['lcsh/sh85080231', 'Malvaceae'], ['lcsh/sh85033302', 'Cotton'],
    ['lcsh/sh85102742', 'Plant fibers'], plant, last,
  ]);
  assert.deepEqual(await solveIdeaPath(cocoa, chocolate), [[cocoa, 'Cocoa'], plant, last]);
  const direct = await solveIdeaPath(cacao, chocolate, { allowDerived: false });
  assert.deepEqual(direct, [
    [cacao, 'Cacao'], ['lcsh/sh85080231', 'Malvaceae'], ['lcsh/sh85033302', 'Cotton'],
    ['lcsh/sh85102742', 'Plant fibers'], plant, ['lcsh/sh85049267', 'Flour'],
    ['lcsh/sh85050184', 'Food'], [chocolate, 'Chocolate'],
  ]);
  assert.ok(direct?.every((step) => step.length === 2));
  assert.deepEqual((await solveIdeaPath('lcsh/sh85113862', 'lcsh/sh85012832'))?.map(([, name]) => name),
    ['Rice', 'Grain', 'Barley', 'Malt', 'Beer']);
  const hops = await goalDistances(chocolate);
  assert.ok(hops && hops === await goalDistances(chocolate));
  for (const [i, [key]] of path.entries()) assert.equal(hops[(await ideaIndexOf(key))!], 5 - i);
  assert.equal(hops[(await ideaIndexOf(cocoa))!], 2);
  const isolated = graph.keys.findIndex((_, index) => graph.neighborsOf(index).length === 0);
  assert.equal(hops[isolated], -1);
  assert.equal(await solveIdeaPath(graph.keys[isolated], chocolate), null);
  assert.equal(await solveIdeaPath('lcsh/unknown', chocolate), null);
  assert.equal(await goalDistances('lcsh/unknown'), null);
  assert.deepEqual((await ideaSuggest('caca'))[0], [cacao, 'Cacao']);
  assert.equal((await ideaSuggest('heart attack'))[0][1], 'Myocardial infarction');
  assert.deepEqual((await ideaSuggest('sh85024603'))[0], [chocolate, 'Chocolate']);
});

test('the current index resolves agency, authorized heading and legal controls', { skip }, async () => {
  const target = {
    'consumer financial protection': 'agency/consumer-financial-protection-bureau',
    CFPB: 'agency/consumer-financial-protection-bureau',
    NSA: 'regsgov/NSA',
    OSHA: 'agency/occupational-safety-and-health-administration',
    Housing: 'lcsh/sh85062603',
    'Section 230': 'usc/47-230',
    'Sec. 230': 'usc/47-230',
    'Title IX': 'usc/20-1681',
  };
  for (const [q, key] of Object.entries(target)) {
    const { exact, all } = await search(q);
    const [t] = await titles([all[0]]);
    assert.equal(`${manifest.lists[t.list].slug}/${t.local}`, key, q);
    if (q !== 'consumer financial protection') assert.equal(exact[0], all[0], q);
    if (q === 'Housing') {
      assert.equal(t.part, null);
      const [subdivision] = (await search('sh99005716')).exact;
      assert.ok(subdivision !== undefined && !all.includes(subdivision));
    }
  }
  const keys = async (ids: number[]) => (await titles(ids)).map((t) => `${manifest.lists[t.list].slug}/${t.local}`);
  assert.deepEqual(await keys((await search('NSA')).exact), ['regsgov/NSA', 'eurovoc/c_eb0b5431']);
  assert.equal((await keys((await search('National Shipping Authority')).exact))[0], 'agency/national-shipping-authority');
  assert.deepEqual(await keys((await search('Title IX')).exact), ['usc/20-1681', 'law/92-318']);
  assert.ok(!(await keys((await search('SEC 230')).all)).includes('usc/47-230'));
  assert.ok((await keys((await search('FAST Act')).exact)).includes('law/114-94'));
  assert.ok((await keys((await search('heart attack')).exact)).includes('mesh/D009203'));
  assert.ok(!(await keys((await search('CFPB')).exact)).includes('agency/federal-reserve-system'));
  const rows = await titles((await search('Mannite')).exact);
  const firstRetired = rows.findIndex((row) => row.status);
  assert.ok(firstRetired > 0 && rows.slice(firstRetired).every((row) => row.status));
  const { things, up } = JSON.parse(file(manifest.ties).toString());
  for (const code of ['EPA', 'OSHA', 'FAA', 'FDA', 'SEC', 'FTC', 'IRS', 'FCC', 'CFPB']) {
    const office = things.findIndex(([key, , short]: string[]) => key.startsWith('agency/') && short === code);
    assert.ok(office >= 0, code);
    assert.ok(up.some(([from, to]: number[]) => to === office && things[from][0].startsWith('ecfr-agency/')), code);
  }
});

test('unknown words cannot turn short searches into partial matches', { skip }, async () => {
  for (const q of ['public health zqvxx', 'water quality blorf', 'federal agency florp', 'brimbleton', 'florpian regulation']) {
    const result = await search(q);
    assert.deepEqual(result.all, [], q);
    assert.ok(!result.corrected && !result.partial, q);
  }
});

test('a format that takes any word is loose', { skip }, async () => {
  const shaped = (await fits('zzqx')).filter((f) => !f.exact && !f.loose);
  assert.deepEqual(shaped, []);
  assert.ok((await fits('01001')).some((f) => !f.loose));
});

test('a retired authorized heading cannot hide an active subdivision', async (t) => {
  const at = place('=housing');
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({ format: 3, avgLength: 1, version: 'v', lists: [{ slug: 'lcsh' }], words: [] });
    const table = new Uint32Array(path.endsWith(`/k/${at[0] % 2048}.bin`) ? [...at, 0, ...at, 1] : []);
    const rows = [['a', 'Housing', 0, null, 0, null, 'Retired'], ['b', 'Housing', 0, null, 0, 'LCSH subdivision', null]];
    const payload = path.endsWith('/t/0.bin') ? JSON.stringify(rows) : new Uint8Array(table.buffer);
    return new Response(Uint8Array.from(gzipSync(payload)));
  });
  await start();
  assert.deepEqual((await search('of')).all, []); // Starting a different index clears broad-word results.
  assert.deepEqual((await search('Housing')).exact, [1, 0]);
});

test('lengths rank short, medium and long primary labels ahead of a one-word secondary match', async (t) => {
  // Primary IDs 128, 130, 131. The second stream restarts at zero.
  const head = Buffer.from(JSON.stringify([['law', 25, 4, 22]]));
  const size = Buffer.alloc(4);
  size.writeUInt32LE(head.length);
  const words = Buffer.concat([size, head, Buffer.from([128, 1, 2, 1, 0, ...Array(21).fill(1)])]);
  const last = Buffer.from(JSON.stringify([['laws', 1, 0, 1]]));
  const other = Buffer.alloc(4);
  other.writeUInt32LE(last.length);
  const requests: string[] = [];
  const gz = (value: Uint8Array) => new Response(Uint8Array.from(gzipSync(value)));
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    requests.push(path);
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({
      version: 'fixture', format: 3, count: 132, avgLength: 3, words: ['law', 'lawn', 'laws'], lists: [],
    });
    if (path.includes('/k/')) return gz(new Uint8Array());
    if (path.endsWith('/w/0.bin')) return gz(words);
    if (path.endsWith('/w/2.bin')) return gz(Buffer.concat([other, last, Buffer.from([0])]));
    if (path.endsWith('/len.bin')) return gz(new Uint8Array(66).fill(0x11).fill(0x33, 64).fill(0xf1, 65));
    throw new Error(`Unexpected request for ${path}`);
  });
  await start();
  assert.deepEqual((await search('xy')).all, []);
  assert.deepEqual((await search('xy law')).all, []); // A missing earlier term closes the prefix gate.
  assert.ok(!requests.some((path) => path.endsWith('/len.bin')));
  const found = await search('law');
  assert.deepEqual(found.all, [130, 128, 131, ...Array.from({ length: 22 }, (_, i) => i)]);
  assert.equal(requests.filter((path) => path.endsWith('/len.bin')).length, 1);
  assert.ok(!requests.some((path) => path.endsWith('/w/1.bin')));
});

test('an agency’s page opens with a whole sentence on what it does', () => {
  assert.equal(purpose('The U.S. Mint makes coins. It is old.'), 'The U.S. Mint makes coins.');
  assert.equal(purpose('It was created by Pub. L. 91-190 in 1970.  \n\nIt protects the air.'), 'It protects the air.');
  assert.equal(purpose('No end here'), '');
  assert.equal(purpose(`${'long '.repeat(80)}. Short one.`), '');
  assert.equal(purpose('It was created by act of 1977. The act provides one department.'), '');
});
