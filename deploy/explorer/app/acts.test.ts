import assert from 'node:assert/strict';
import { test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import type { VNode } from 'preact';
import { createServer } from 'vite';
import type { Extra, Item, List, Neighbor } from './src/data.ts';
import { MANIFEST_FILE } from './src/data.ts';
import { DATA_BASE } from './src/config.ts';

async function uiServer(t: TestContext) {
  const server = await createServer({
    root: fileURLToPath(new URL('./', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  return server;
}

function textOf(node: unknown): string {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  if (typeof node === 'object' && 'props' in node) {
    const { type, props } = node as VNode<{ children?: unknown }>;
    return textOf(typeof type === 'function' ? (type as (props: unknown) => unknown)(props) : props.children);
  }
  return '';
}

function findNodes(node: unknown, pred: (v: VNode<Record<string, unknown>>) => boolean, out: VNode<Record<string, unknown>>[] = []) {
  if (node == null || typeof node !== 'object') return out;
  if (Array.isArray(node)) {
    for (const child of node) findNodes(child, pred, out);
    return out;
  }
  const v = node as VNode<Record<string, unknown>>;
  if (pred(v)) out.push(v);
  if (v.props && 'children' in v.props) findNodes(v.props.children, pred, out);
  return out;
}

test('Act suppresses "the" for Public Law, possessive Law/Act names, and keeps it otherwise', async (t) => {
  const server = await uiServer(t);
  const { Act } = await server.ssrLoadModule('/src/ui.tsx') as typeof import('./src/ui.tsx');
  const cases: [[string, string, string], string][] = [
    [['law/115-232', 'Public Law 115-232', ''], 'Public Law 115-232'],
    [['law/113-4', "Billy's Law", ''], "Billy's Law"],
    [['law/106-468', "Kristen's Act", ''], "Kristen's Act"],
    [['law/116-165', "Savanna's Act", ''], "Savanna's Act"],
    [['law/114-119', "International Megan's Law to Prevent Child Exploitation", ''], "International Megan's Law to Prevent Child Exploitation"],
    [['law/105-277', "Children's Online Privacy Protection Act of 1998", ''], "the Children's Online Privacy Protection Act of 1998"],
    [['law/1948-758', 'Federal Water Pollution Control Act', 'Clean Water Act'], 'the Federal Water Pollution Control Act, also called the Clean Water Act'],
    [['law/92-318', 'Education Amendments of 1972', 'Title IX'], 'the Education Amendments of 1972, also called Title IX'],
    [['law/96-510', 'Comprehensive Environmental Response, Compensation, and Liability Act of 1980', 'CERCLA'], 'the Comprehensive Environmental Response, Compensation, and Liability Act of 1980, also called CERCLA'],
    [['law/114-119', 'Example Act', "Megan's Law"], "the Example Act, also called Megan's Law"],
  ];
  for (const [act, expected] of cases) {
    assert.equal(textOf(Act({ act })), expected);
  }
});

test('lined preserves double hyphens in law names and converts subject heading subdivisions', async (t) => {
  const server = await uiServer(t);
  const { lined } = await server.ssrLoadModule('/src/ui.tsx') as typeof import('./src/ui.tsx');
  assert.equal(
    lined('Magnuson-Moss Warranty--Federal Trade Commission Improvement Act', 'law/93-637'),
    'Magnuson-Moss Warranty--Federal Trade Commission Improvement Act',
  );
  assert.equal(lined('Coffee--Processing', 'lcsh/sh85027699'), 'Coffee › Processing');
  assert.equal(lined('Coffee--Processing'), 'Coffee › Processing');
});

test('rowItem assigns unique keys when two named acts share one Public Law key and preserves law hyphens', async (t) => {
  const server = await uiServer(t);
  const { rowItem } = await server.ssrLoadModule('/src/ui.tsx') as typeof import('./src/ui.tsx');
  const rendered = [
    { key: 'law/104-127', label: 'Commodity Promotion, Research, and Information Act of 1996' },
    { key: 'law/104-127', label: 'Popcorn Promotion, Research, and Consumer Information Act' },
    { key: 'law/93-637', label: 'Magnuson-Moss Warranty--Federal Trade Commission Improvement Act' },
  ].map(rowItem);
  const keys = rendered.map((v) => v.key);
  assert.equal(new Set(keys).size, 3);
  assert.ok(textOf(rendered[2]).includes('Magnuson-Moss Warranty--Federal Trade Commission Improvement Act'));
  assert.equal(rowItem({ key: 'law/104-127', id: 'custom-id', label: 'Same' }).key, 'custom-id');
  const bolds = findNodes(rendered[2], (v) => v.type === 'b');
  assert.equal(textOf(bolds[0]), 'Magnuson-Moss Warranty--Federal Trade Commission Improvement Act');
});

test('countOtherLaws counts distinct laws across acts and cited edges, and orderHouseParts pins lead first', async (t) => {
  const server = await uiServer(t);
  const { countOtherLaws, orderHouseParts } = await server.ssrLoadModule('/src/house.tsx') as typeof import('./src/house.tsx');
  const sameLawActs: [string, string, string, string[]][] = [
    ['law/104-127', 'Commodity Promotion, Research, and Information Act of 1996', '', ['7-7411']],
    ['law/104-127', 'Popcorn Promotion, Research, and Consumer Information Act', '', ['7-7481']],
  ];
  assert.deepEqual(countOtherLaws(sameLawActs, []), { act: sameLawActs[0], others: 0 });
  assert.deepEqual(countOtherLaws(sameLawActs, ['law/104-127']), { act: sameLawActs[0], others: 0 });
  assert.deepEqual(countOtherLaws(sameLawActs, ['law/99-198']), { act: sameLawActs[0], others: 1 });
  assert.deepEqual(countOtherLaws(sameLawActs, ['law/99-198', 'law/102-550']), { act: sameLawActs[0], others: 2 });
  const twoLawActs: [string, string, string, string[]][] = [
    ['law/104-127', 'Commodity Promotion, Research, and Information Act of 1996', '', ['7-7411']],
    ['law/102-550', 'Residential Lead-Based Paint Hazard Reduction Act of 1992', '', ['42-4852d']],
  ];
  assert.deepEqual(countOtherLaws(twoLawActs, [], 'law/102-550'), { act: twoLawActs[1], others: 1 });
  assert.deepEqual(countOtherLaws([], ['law/99-198']), { act: undefined, others: 0 });
  const topicParts = [
    { key: 'cfr/16-1250', label: 'Safety Standard Mandating ASTM F963 for Toys', code: '16 CFR Part 1250' },
    { key: 'cfr/16-1501', label: 'Small Parts', code: '16 CFR Part 1501' },
  ];
  assert.deepEqual(orderHouseParts(topicParts, 'cfr/16-1501', { n: 'Small Parts', c: '16 CFR Part 1501' }), {
    parts: [topicParts[1], topicParts[0]],
    inTopic: true,
    total: 2,
  });
  assert.deepEqual(orderHouseParts([topicParts[0]], 'cfr/16-1501', { n: 'small parts', c: '16 CFR Part 1501' }), {
    parts: [{ key: 'cfr/16-1501', label: 'Small parts', code: '16 CFR Part 1501' }, topicParts[0]],
    inTopic: false,
    total: 1,
  });
});

test('sameLawNote applies Act article rules and answerFor preserves law hyphens and tolerates missing x.of/x.acts', async (t) => {
  const server = await uiServer(t);
  const { answerFor, sameLawNote } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const { start } = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  assert.equal(
    sameLawNote([
      ['law/104-127', 'Commodity Promotion, Research, and Information Act of 1996', '', ['7-7411']],
      ['law/104-127', 'Popcorn Promotion, Research, and Consumer Information Act', '', ['7-7481']],
    ], 'law/104-127', 1),
    '. It is part of the same law as the Commodity Promotion, Research, and Information Act of 1996',
  );
  assert.equal(
    sameLawNote([
      ['law/106-468', "Kristen's Act", '', ['34-40504']],
      ['law/106-468', 'Public Law 106-468', '', ['34-40505']],
    ], 'law/106-468', 1),
    ". It is part of the same law as Kristen's Act",
  );
  assert.equal(
    sameLawNote([
      ['law/115-232', 'Public Law 115-232', '', ['50-4801']],
      ['law/115-232', 'Export Control Reform Act of 2018', '', ['50-4811']],
    ], 'law/115-232', 1),
    '. It is part of the same law as Public Law 115-232',
  );
  const uscList = { slug: 'usc' } as List;
  const cfrList = { slug: 'cfr' } as List;
  const uscItem: Item = { l: 0, k: '33-1251', n: '33 U.S.C. § 1251', x: { state: 'current' } };
  const cfrItem: Item = { l: 1, k: '7-1214', n: 'Christmas Tree Order', x: { authority: ['7 U.S.C. 7411', null, null, '2026-12-21'] } };
  assert.equal(textOf(answerFor({ item: uscItem, list: uscList, edges: [], past: null }).content), 'It is in the current U.S. Code.');
  // A repealed number still prints in every edition, so its last edition says nothing. Where the text went does.
  const old = (x: Item['x']) => textOf(answerFor({ item: { ...uscItem, x }, list: uscList, edges: [], past: null }).content);
  assert.equal(old({ state: 'repealed', years: [['1994', '2024']], to: [['54', '100904', '54-100904', false, false]] } as never), 'It was repealed and is no longer in the current U.S. Code. Its text went to 54 U.S.C. § 100904.');
  assert.equal(old({ state: 'transferred', years: [], to: [['34', '30101', '34-30101', false, false], ['34', '30102', '34-30102', false, false]] } as never), 'It was transferred to 34 U.S.C. § 30101 and 34 U.S.C. § 30102.');
  assert.equal(old({ state: 'omitted', years: [['1994', '2024']], to: [['5', '1', '5-1', false, true]] } as never), 'It was omitted from the current U.S. Code.');
  assert.equal(old({ state: 'gone', years: [['1994', '1997']] } as never), 'It is not in force in the current U.S. Code. It last appeared in 1997.');
  assert.equal(textOf(answerFor({ item: cfrItem, list: cfrList, edges: [], past: null }).content), 'Its authority note is below.');
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    assert.equal(path, `${DATA_BASE}${MANIFEST_FILE}`);
    return Response.json({ format: 3, avgLength: 1, version: 'fixture', lists: [{ slug: 'law' }], sources: [] });
  });
  await start();
  const cfrWithLaw: Item = {
    l: 1,
    k: '16-700',
    n: 'Warranty Rule',
    x: { authority: ['Pub. L. 93-637', null, null, '2026-12-21'] },
    e: [['authority', [], [[0, '93-637', 'Magnuson-Moss Warranty--Federal Trade Commission Improvement Act', 0]]]],
  };
  assert.equal(
    textOf(answerFor({ item: cfrWithLaw, list: cfrList, edges: [['authority', [], [[0, '93-637', 'Magnuson-Moss Warranty--Federal Trade Commission Improvement Act', 0]]]], past: null }).content),
    'It cites the Magnuson-Moss Warranty--Federal Trade Commission Improvement Act.',
  );
});

test('a cited range is one piece, and the acts named are not called the only ones when a note cites more', async (t) => {
  const server = await uiServer(t);
  const { answerFor } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const { start } = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    assert.equal(path, `${DATA_BASE}${MANIFEST_FILE}`);
    return Response.json({ format: 3, avgLength: 1, version: 'fixture', lists: [{ slug: 'law' }, { slug: 'usc' }], sources: [] });
  });
  await start();
  const list = { slug: 'cfr' } as List;
  const says = (x: Item['x'], ...laws: Neighbor[]) => {
    const item: Item = { l: 2, k: '1-1', n: 'A rule', x: { authority: ['As cited', '', '', '2026-12-21'], ...x } };
    return textOf(answerFor({ item, list, edges: [['authority', [], laws]], past: null }).content);
  };
  const section = (local: string): Neighbor => [1, local, local, 0];
  const popcorn: [string, string, string, string[]] = ['law/104-127', 'Popcorn Act', '', ['7-7481', '7-7491']];
  const ends = [section('7-7481'), section('7-7491')];
  assert.equal(says({ acts: [popcorn], ranges: [['7-7481', '7-7491', true]], linked: 'all' }, ...ends), 'It rests on the Popcorn Act, at 7 U.S.C. §§ 7481 to 7491.');
  // "It rests on" is only for a note with nothing left unlinked.
  assert.equal(says({ acts: [popcorn], ranges: [['7-7481', '7-7491', true]], linked: 'some' }, ...ends), 'It cites the Popcorn Act, at 7 U.S.C. §§ 7481 to 7491, among others.');
  assert.equal(says({ linked: 'all', authority: ['31 U.S.C. 3701, et seq.', '', '', '2026-12-21'] }, section('31-3701')), 'It rests on 31 U.S.C. § 3701 onward.');
  const social: [string, string, string, string[]] = ['law/1935-ch531', 'Social Security Act', '', ['42-670', '42-1302']];
  assert.equal(says({ acts: [social], linked: 'all', authority: ['42 U.S.C. 670(a)(1) et seq.; 42 U.S.C. 1302.', '', '', '2026-12-21'] }, section('42-670'), section('42-1302')), 'It rests on the Social Security Act, at 42 U.S.C. § 670 onward and 42 U.S.C. § 1302.');
  // Other acts lie between the ends, so the page names the act and the range, and does not say that the rule rests on this one.
  assert.equal(says({ acts: [popcorn], ranges: [['7-7481', '7-7491', false]], linked: 'all' }, ...ends), 'It cites the Popcorn Act, at 7 U.S.C. §§ 7481 to 7491.');
  // A law that one section or subpart is issued under is not one that the whole rule rests on.
  for (const only of ['Section 172.4 is also issued under 31 U.S.C. 9701.', 'Subpart A, issued under 31 U.S.C. 9701.']) {
    assert.match(says({ linked: 'all', authority: [`7 U.S.C. 136. ${only}`, '', '', '2026-12-21'] }, section('7-136'), section('31-9701')), /^It cites /);
  }
  // One section keeps its heading also when the note cites more.
  assert.equal(says({ linked: 'some' }, [1, '46-70041', '46 U.S.C. § 70041: Regattas and marine parades', 0]), 'It cites 46 U.S.C. § 70041: Regattas and marine parades, among others.');
  // The ends are parts of two acts.
  assert.equal(says({ acts: [[...popcorn.slice(0, 3), ['7-7481']] as typeof popcorn], ranges: [['7-7481', '7-7491', false]] }, ...ends), 'It cites the Popcorn Act and Title 7 of the U.S. Code, among others.');
  // A note under "Subpart a" does not speak for the whole rule.
  assert.equal(says({ linked: 'all', authority: ['38 U.S.C. 501(a).', 'Subpart a', '', '2026-12-21'] }, section('38-501')), 'It cites 38-501.');
  const more = ['7-1', '7-2', '7-3', '7-4'];
  const seed: [string, string, string, string[]] = ['law/1-1', 'Seed Act', '', more.slice(0, 2)];
  const feed: [string, string, string, string[]] = ['law/1-2', 'Feed Act', '', more.slice(2)];
  assert.equal(says({ acts: [seed, feed] }, ...more.map(section)), 'It cites sections of the Seed Act and the Feed Act.');
  assert.equal(says({ acts: [seed, feed] }, ...more.map(section), [0, '107-319', 'Public Law 107-319', 0]), 'It cites the Seed Act; the Feed Act; and Public Law 107-319.');
  // The act that the note is about comes first: the one cited "et seq.", then the one with the most sections. Loose sections go by their title.
  const note = { authority: ['7 U.S.C. 1, 2; 7 U.S.C. 3 et seq.; 26 U.S.C. 21, 25, 7805', '', '', '2026-12-21'] as [string, string, string, string] };
  assert.equal(says({ acts: [seed, ['law/1-2', 'Feed Act', '', ['7-3']]], ...note }, ...['7-1', '7-2', '7-3', '26-21', '26-25', '26-7805'].map(section)), 'It cites sections of the Feed Act; the Internal Revenue Code; and the Seed Act.');
  // Two acts where one carries an "also called" alias or comma need semicolon separation.
  const cwa: [string, string, string, string[]] = ['law/1948-ch758', 'Federal Water Pollution Control Act', 'Clean Water Act', ['33-1251', '33-1321']];
  const caa: [string, string, string, string[]] = ['law/1955-ch360', 'Clean Air Act', '', ['42-7401', '42-7402']];
  assert.equal(
    says({ acts: [cwa, caa] }, ...['33-1251', '33-1321', '42-7401', '42-7402'].map(section)),
    'It cites sections of the Federal Water Pollution Control Act, also called the Clean Water Act; and the Clean Air Act.',
  );
  // Pre-rebuild records lack x.ranges; a spans edge still prevents claiming every section is from the named acts.
  const preRebuild: Item = { l: 2, k: '1-2', n: 'Legacy rule', x: { authority: ['As cited', '', '', '2026-12-21'], acts: [popcorn] } };
  assert.equal(
    textOf(answerFor({ item: preRebuild, list, edges: [['authority', [], ends], ['spans', [], [section('7-7482')]]], past: null }).content),
    'It cites the Popcorn Act, among others.',
  );
  // Chained range whose second endpoint is absent from sections must not repeat the middle endpoint, and underscores display as spaces.
  assert.equal(
    says({ acts: [['law/104-127', 'Popcorn Act', '', ['7-7481', '7-7491_a']]], ranges: [['7-7481', '7-7491_a', true], ['7-7491_a', '7-7499', true]], linked: 'all' }, section('7-7481'), section('7-7491_a')),
    'It rests on the Popcorn Act, at 7 U.S.C. §§ 7481 to 7491 a.',
  );
  // Executive order formatting (titled vs bare) and agency writer "The " prefix / exemptions.
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    assert.equal(path, `${DATA_BASE}${MANIFEST_FILE}`);
    return Response.json({ format: 3, avgLength: 1, version: 'fixture', lists: [{ slug: 'law' }, { slug: 'usc' }, { slug: 'eo' }, { slug: 'agency' }], sources: [] });
  });
  await start();
  const withEdges = (x: Item['x'], authority: Neighbor[], writers: Neighbor[] = []) => {
    const item: Item = { l: 2, k: '1-3', n: 'A rule', x: { authority: ['As cited', '', '', '2026-12-21'], ...x } };
    return textOf(answerFor({ item, list, edges: [['authority', [], authority], ['writtenby', [], writers]], past: null }).content);
  };
  assert.equal(
    withEdges({ linked: 'all' }, [[2, '12866', 'Regulatory Planning and Review', 0]], [[3, 'epa', 'Environmental Protection Agency', 0]]),
    'The Environmental Protection Agency writes it. It rests on Executive Order 12866, “Regulatory Planning and Review”.',
  );
  assert.equal(
    withEdges({ linked: 'all' }, [[2, '7523', 'Executive Order 7523', 0]], [[3, 'cbp', 'U.S. Customs and Border Protection', 0]]),
    'U.S. Customs and Border Protection writes it. It rests on Executive Order 7523.',
  );
  assert.equal(
    withEdges({ linked: 'all' }, [[2, '7523', 'Executive Order 7523', 0]], [[3, 'bureau-of-the-fiscal-service', 'Bureau of the Fiscal Service', 0], [3, 'fiscal-service', 'Fiscal Service', 0]]),
    'The Bureau of the Fiscal Service writes it. It rests on Executive Order 7523.',
  );
  assert.equal(
    withEdges({ linked: 'all' }, [[2, '7523', 'Executive Order 7523', 0]], [[3, 'fpi', 'Federal Prison Industries, Inc.', 0]]),
    'Federal Prison Industries, Inc. writes it. It rests on Executive Order 7523.',
  );
  // A note can cite whole chapters. An appendix cited beside sections is not a chapter.
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    assert.equal(path, `${DATA_BASE}${MANIFEST_FILE}`);
    return Response.json({ format: 3, avgLength: 1, version: 'fixture', lists: [{ slug: 'law' }, { slug: 'usc' }, { slug: 'usc-title' }], sources: [] });
  });
  await start();
  const citing = (text: string, titles: string[], ...local: string[]) => {
    const item: Item = { l: 3, k: '1-4', n: 'A rule', x: { authority: [text, '', '', '2026-12-21'] } };
    return textOf(answerFor({ item, list, edges: [['authority', [], local.map(section)], ['cites', [], titles.map((title): Neighbor => [2, title, title, 0])]], past: null }).content);
  };
  assert.equal(citing('29 U.S.C. 49k; 38 U.S.C. chapters 41 and 42.', ['38'], '29-49k'), 'It cites parts of Title 38 of the U.S. Code; and 29-49k.');
  assert.equal(citing('49 U.S.C. Subtitle I and Chapters 401, 411; 42 U.S.C. 4321', ['49'], '42-4321'), 'It cites parts of Title 49 of the U.S. Code; and 42-4321.');
  assert.equal(citing('5 U.S.C. app 3; 15 U.S.C. 636i', ['5'], '15-636i'), 'It cites 15-636i.');
});

test('an act that is one part of a larger law names that law too', async (t) => {
  const server = await uiServer(t);
  const { answerFor, sameLawNote } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const whole = 'Dodd-Frank Wall Street Reform and Consumer Protection Act';
  const item: Item = { l: 0, k: '12-5511', n: '12 U.S.C. § 5511', x: { state: 'current', of: ['law/111-203', 'Consumer Financial Protection Act of 2010', '', '1021', whole] } };
  assert.equal(
    textOf(answerFor({ item, list: { slug: 'usc' } as List, edges: [], past: null }).content),
    `It is in the current U.S. Code. It is section 1021 of the Consumer Financial Protection Act of 2010 (part of the ${whole}).`,
  );
  assert.equal(sameLawNote([['law/111-203', 'Consumer Financial Protection Act of 2010', '', ['12-5511'], whole]], 'law/111-203', 0), `. It is part of the ${whole}`);
  assert.equal(
    sameLawNote([
      ['law/111-203', 'Consumer Financial Protection Act of 2010', '', ['12-5511'], whole],
      ['law/111-203', whole, '', ['12-5301']],
    ], 'law/111-203', 1),
    '. It includes the Consumer Financial Protection Act of 2010',
  );
});

test('connect does not report an included common section as left out, and onlyCommon rejects empty places', async (t) => {
  const { gzipSync } = await import('node:zlib');
  const server = await uiServer(t);
  const { connect, isAct, onlyCommon } = await server.ssrLoadModule('/src/connect.ts') as typeof import('./src/connect.ts');
  const { MANIFEST_FILE, start } = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  const { place } = await server.ssrLoadModule('/src/text.ts') as typeof import('./src/text.ts');
  const gz = (bytes: Uint8Array) => new Uint8Array(gzipSync(bytes));
  // Doc 0: law/93-579 (Privacy Act, wrote only wide section usc/5-552a)
  // Doc 1: agency/other (writes cfr/99-1, which does not cite usc/5-552a)
  // Doc 2: law/85-619 (another law that also wrote only wide section usc/5-552a)
  // Doc 3: law/99-999 (an act with zero places in the Code)
  const items: Item[] = [
    { l: 0, k: '93-579', n: 'Privacy Act', x: { wrote: [['5-552a', '3', '5 U.S.C. § 552a']] } },
    { l: 1, k: 'other', n: 'Other Agency' },
    { l: 0, k: '85-619', n: 'Housekeeping Statute', x: { wrote: [['5-552a', '1', '5 U.S.C. § 552a']] } },
    { l: 0, k: '99-999', n: 'Unplaced Act', x: { wrote: [] } },
  ];
  const keys = ['law/93-579', 'agency/other', 'law/85-619', 'law/99-999'];
  const keyBuckets = new Map<number, [string, number][]>();
  keys.forEach((key, doc) => {
    const bucket = place(key)[0] % 2048;
    keyBuckets.set(bucket, [...(keyBuckets.get(bucket) ?? []), [key, doc]]);
  });
  const tiesDoc = {
    things: [
      ['usc/5-552a', '5 U.S.C. § 552a'],
      ['agency/other', 'Other Agency'],
      ['agency/citing', 'Citing Agency'],
    ],
    parts: [
      ['99-1', 'Other Rule', [1], []],
      ['1-1', 'Privacy Rule', [0, 2], []],
    ],
    up: [],
    wide: [0],
  };
  t.mock.method(globalThis, 'fetch', async (input: string) => {
    const path = String(input);
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) {
      return Response.json({
        format: 3,
        avgLength: 1,
        version: 'connect-fixture',
        firsts: [0],
        ties: 'ties',
        lists: [
          { slug: 'law', publisher: 'House', date: '2026-08-24' },
          { slug: 'agency', publisher: 'Federal Register', date: '2026-08-24' },
        ],
        sources: [],
      });
    }
    if (path.endsWith('/ties.bin')) return new Response(gz(new TextEncoder().encode(JSON.stringify(tiesDoc))));
    if (path.endsWith('/d/0.bin')) return new Response(gz(new TextEncoder().encode(JSON.stringify(items))));
    const keyMatch = path.match(/\/k\/(\d+)\.bin$/);
    if (keyMatch) {
      const rows = (keyBuckets.get(Number(keyMatch[1])) ?? [])
        .map(([key, doc]) => [...place(key), doc])
        .sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
      return new Response(gz(new Uint8Array(new Uint32Array(rows.flat()).buffer)));
    }
    throw new Error(`Unexpected fetch: ${path}`);
  });
  await start();
  // Tighten isAct to numbered/chaptered acts only.
  assert.equal(isAct('law/93-579'), true);
  assert.equal(isAct('law/1948-ch758'), true);
  assert.equal(isAct('law/2020-named-only'), false);
  // Empty placesOf must not satisfy onlyCommon.
  assert.equal(onlyCommon({ partCount: 0, near: new Map(), spans: new Map(), names: new Map(), inside: new Map(), wide: new Set(['usc/5-552a']) }, 'law/99-999', []), false);
  // Privacy Act vs non-citing agency: meets[0] is true, so common[0] must NOT claim usc/5-552a was left out.
  const lawVsAgency = await connect('law/93-579', 'agency/other');
  assert.equal(lawVsAgency?.found.kind, 'none');
  if (lawVsAgency?.found.kind === 'none') {
    assert.deepEqual(lawVsAgency.found.common, [[], []]);
    assert.deepEqual(lawVsAgency.found.counts, [1, 1]);
  }
  // Law vs law: meets is false for both, so usc/5-552a IS reported as left out.
  const lawVsLaw = await connect('law/93-579', 'law/85-619');
  assert.equal(lawVsLaw?.found.kind, 'none');
  if (lawVsLaw?.found.kind === 'none') {
    assert.deepEqual(lawVsLaw.found.common, [['usc/5-552a'], ['usc/5-552a']]);
  }
});

test('a form in both inventories keeps its approval and distinguishes a past expiration', async (t) => {
  const server = await uiServer(t);
  const { formStatus } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const form: Extra = { in2001: true, requests: [['202408-0938-001', 'Active', '2024-09-04', '2027-09-30']] };
  const status = (date: string) => formStatus(form, date);
  assert.deepEqual(status('2026-12-27'), { over: false, inventory: 'Active · Also listed in 2001', past: false });
  assert.equal(status('2027-09-30').past, false);
  assert.deepEqual(status('2027-10-01'), { over: true, inventory: 'Also listed in the 2001 inventory', past: true });
  assert.ok(!formStatus({ in2001: true }, '2026-12-27').inventory);
});

test('a closed agency gives its end date once and keeps the explanation and source', async (t) => {
  const server = await uiServer(t);
  const { answerFor, Details } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const scope = 'The America COMPETES Act removed the law that had created it.';
  const source = 'https://www.govinfo.gov/content/pkg/STATUTE-121/pdf/STATUTE-121-Pg572.pdf';
  const item = { l: 0, k: 'technology-administration', n: 'Technology Administration', s: 'Closed',
    x: { closed: ['2007-08-09', scope, source] } } as Item;
  const props = { item, list: { slug: 'agency' } as List, edges: [], past: null, ended: true };
  const details = Details(props);
  assert.equal(textOf(answerFor(props).content), 'It ended on Aug 9, 2007.');
  assert.doesNotMatch(textOf(details), /Aug 9, 2007/);
  assert.ok(textOf(details).includes(scope));
  assert.equal(findNodes(details, (v) => v.type === 'a' && v.props.href === source).length, 1);
});

test('a law named by a later act says so, and a title that GovInfo may have cut off is not called full', async (t) => {
  const server = await uiServer(t);
  const { answerFor, mayBeCut } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const says = (k: string, n: string, made: string) => textOf(answerFor({
    item: { l: 0, k, n, x: { act: [made, ''], sections: [] } } as unknown as Item, list: { slug: 'law' } as List, edges: [], past: null,
  }).content);
  assert.match(says('91-173', 'Federal Mine Safety and Health Act of 1977', '1969-12-30'), /became law on Dec 30, 1969, before it had this name\./);
  // Named for the next fiscal year, or known only by a title that names another act.
  assert.doesNotMatch(says('99-170', 'National Aeronautics and Space Administration Authorization Act of 1986', '1985-12-05'), /before it had/);
  assert.doesNotMatch(says('92-277', 'Public Law 92-277: An Act to amend the Manpower Development and Training Act of 1982', '1972-04-24'), /before it had/);
  const cut = (k: string, d: string) => mayBeCut({ l: 0, k, n: '', d } as Item);
  assert.ok(cut('91-596', `${'a'.repeat(251)} inf`));
  assert.ok(!cut('91-190', `${'a'.repeat(230)}, and for other purposes`));
  assert.ok(!cut('91-596', 'An Act to assure safe working conditions'));
  assert.ok(!cut('111-96', 'a'.repeat(254)));
});

test('only the words of the house, in a row and in either number, lead to its lines', async (t) => {
  const server = await uiServer(t);
  const { lineOn, thingIn } = await server.ssrLoadModule('/src/house.tsx') as typeof import('./src/house.tsx');
  const found = (q: string) => thingIn(q)?.name;
  assert.equal(found('is popcorn regulated'), 'Popcorn');
  assert.equal(found('can i have a pet in public housing'), 'Pets');
  assert.equal(found('who makes bunk bed rules'), 'Bunk beds');
  for (const q of ['petting zoo rules', 'televised debates', 'is there lead in the paint', 'carpet cleaning', '']) assert.equal(found(q), undefined, q);
  assert.equal(lineOn('16-1750')?.says, 'A refrigerator door has to open from the inside.');
  assert.equal(lineOn('16-1751'), undefined);
});

test('FromHouse links directly to the Federal Register topic without looping through /rules/', async (t) => {
  const server = await uiServer(t);
  const { FromHouse } = await server.ssrLoadModule('/src/question.tsx') as typeof import('./src/question.tsx');
  const cases: [string, string, string][] = [
    ['medicine cabinet', '/record/?id=cfr/16-1700', '/record/?id=fr-topic/019fc4eb-9000-7257-a969-cfa1d441ed6d'],
    ['lead paint', '/record/?id=cfr/40-745', '/record/?id=fr-topic/019fc4eb-9000-783d-8224-ce4769eac44f'],
    ['refrigerator door', '/record/?id=cfr/16-1750', '/record/?id=fr-topic/019fc4eb-9000-7fb8-ab82-89a027d3e47a'],
    ['is popcorn regulated', '/record/?id=cfr/7-1215', '/record/?id=fr-topic/019fc4eb-9000-7c0d-92e3-cf2d931ddfd1'],
  ];
  for (const [q, ruleHref, topicHref] of cases) {
    const node = FromHouse({ q });
    assert.ok(node, q);
    const hrefs = findNodes(node, (v) => v.type === 'a').map((v) => v.props.href);
    assert.deepEqual(hrefs, [ruleHref, topicHref], q);
    assert.ok(!hrefs.some((href) => String(href).startsWith('/rules/')), q);
    assert.match(textOf(node), /every regulation under that subject/);
  }
  assert.equal(FromHouse({ q: 'petting zoo rules' }), null);
});

test('the chapter of Title 10 and the Monetary Offices appear in CFR openings', async (t) => {
  const server = await uiServer(t);
  const { answerFor } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const { start } = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    format: 3, avgLength: 1, version: 'fixture', lists: [{ slug: 'law' }, { slug: 'usc-title' }, { slug: 'agency' }], sources: [],
  }));
  await start();
  const list = { slug: 'cfr' } as List;
  for (const word of ['Chap', 'Chap.', 'Chapter', 'Ch.']) {
    const item: Item = { l: 3, k: '32-243', n: 'Ratemaking', x: {
      authority: [`Pub. L. 112-81, 10 U.S.C. ${word} 931, Section 9511a.`, null, null, '2026-12-17'],
    } };
    const answer = answerFor({ item, list, past: null, edges: [
      ['cites', [], [[1, '10', 'Armed Forces', 0]]],
      ['authority', [], [[0, '112-81', 'Public Law 112-81', 0]]],
    ] });
    assert.match(textOf(answer.content), /parts of Title 10 of the U\.S\. Code;? and Public Law 112-81/);
  }
  const writer = (slug: string, name: string) => textOf(answerFor({
    item: { l: 3, k: '31-100', n: 'Exchange of Paper Currency and Coin' },
    list, past: null, edges: [['writtenby', [], [[2, slug, name, 0]]]],
  }).content).trim();
  assert.equal(writer('monetary-offices', 'Monetary Offices'), 'The Monetary Offices write it.');
  assert.equal(writer('treasury-department', 'Treasury Department'), 'The Treasury Department writes it.');
});

test('Public Law 91-375 ranks 21 distinct places above 17 even when both titles have 21 rows', async (t) => {
  const server = await uiServer(t);
  const { lawBars } = await server.ssrLoadModule('/src/record.tsx') as typeof import('./src/record.tsx');
  const rows = (title: string, places: number) => Array.from({ length: 21 }, (_, i) => [i, title, String(i % places)]);
  const bars = lawBars([...rows('39', 17), ...rows('5', 21), ...rows('12', 2), ...rows('2', 2)]);
  assert.deepEqual(bars.map(({ title, size }) => [title, size]), [['5', 21], ['39', 17], ['2', 2], ['12', 2]]);
  assert.equal(bars[1].moves.length, 21);
});
