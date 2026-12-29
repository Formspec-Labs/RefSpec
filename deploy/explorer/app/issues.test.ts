import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { createServer } from 'vite';
import { MANIFEST_FILE, namesFor, pickWordFiles, samBridge, start, type Extra, type Source } from './src/data.ts';
import { connectStart, englishNames, goalDistances, ideaGraph, ideaNamed, leadsToRules, otherTopics, solveIdeaPath, ideasFor, shouldShowIdeaFirst, solution, split, tierOf, type Idea, type Member, type Topic } from './src/ideas.ts';
import { agencyMatcher } from './src/passage.ts';
import { fold, place } from './src/text.ts';
import { attested, GRADE, GROUPS, MAP_GROUPS, matchDirection, namedLawLinks, sectionsOf, TIES, uscStateText, WORDS_ONLY } from './src/words.ts';
import { DATA_BASE } from './src/config.ts';

test('pickWordFiles skips LCSH numeric sh buckets for alphabetic words', () => {
  const words = [
    'sa',
    'sh',
    'sh00001000',
    'sh00005000',
    'sh85000100',
    'sh85020000',
    'sh85040000',
    'sh85060000',
    'sh85080000',
    'sh85100000',
    'sh85120000',
    'sh85140000',
    'sh90000000',
    'sh95000000',
    'sh99000000',
    'shadow',
    'shelter',
    'short',
    'si',
  ];
  const picked = pickWordFiles(words, 'shlter', 12);
  const labels = picked.map((i) => words[i]);
  assert.ok(labels.includes('shelter'), labels.join(', '));
  assert.ok(!labels.includes('sh00001000'), labels.join(', '));
});

test('shouldShowIdeaFirst puts exact agency, law, or regulation matches ahead of subject ideas', () => {
  assert.equal(shouldShowIdeaFirst(true, ['agencies']), false);
  assert.equal(shouldShowIdeaFirst(true, ['laws']), false);
  assert.equal(shouldShowIdeaFirst(true, ['regulations']), false);
  assert.equal(shouldShowIdeaFirst(true, ['subjects']), true);
  assert.equal(shouldShowIdeaFirst(true, []), true);
  assert.equal(shouldShowIdeaFirst(false, ['subjects']), false);
  assert.equal(shouldShowIdeaFirst(true, ['subjects'], 'gnd'), false);
});

test('an idea that leads to no regulation goes first only when no agency, law or regulation matches', () => {
  const heading: Idea = { k: 'lcsh/a', n: 'Income', m: [] };
  const leading: Idea[] = [
    { ...heading, r: 3 },
    { ...heading, t: [['sent', 'Immunization', 10, 1]] },
    { ...heading, nr: [['lcsh/wages', 'Wages', 157, 'v']] },
  ];
  for (const idea of leading) {
    assert.equal(leadsToRules(idea), true);
    assert.equal(shouldShowIdeaFirst(true, ['subjects'], undefined, idea, 40), true);
    assert.equal(shouldShowIdeaFirst(true, ['subjects'], undefined, idea), true);
    // An exact agency, law or regulation still comes first, and so does English before a translation.
    assert.equal(shouldShowIdeaFirst(true, ['regulations'], undefined, idea, 0), false);
    assert.equal(shouldShowIdeaFirst(true, [], 'gnd', idea, 0), false);
  }
  // Topics to try and titles that name it are not regulations filed anywhere near it.
  const empty: Idea[] = [heading, { ...heading, r: 0, t: [], nr: [] }, { ...heading, o: [['up', 'Finance', 9]], p: [['26-1', 'Income taxes', '26 CFR Part 1', 'Income']] }];
  for (const idea of empty) {
    assert.equal(leadsToRules(idea), false);
    assert.equal(shouldShowIdeaFirst(true, ['subjects'], undefined, idea, 3), false);
    assert.equal(shouldShowIdeaFirst(true, ['subjects'], undefined, idea, 0), true);
    // Nobody counted the agencies, laws and regulations, so nobody may say that there were none.
    assert.equal(shouldShowIdeaFirst(true, ['subjects'], undefined, idea), false);
  }
  // A caller that passes no idea gets the answer it always got.
  assert.equal(shouldShowIdeaFirst(true, ['subjects'], undefined, null, 3), true);
  assert.equal(shouldShowIdeaFirst(false, [], undefined, leading[0], 0), false);
});

test('a member stands in one of three groups by who vouches for it', () => {
  assert.deepEqual([tierOf('', 'lcsh'), tierOf('', 'fr-topic'), tierOf('same', 'mesh'), tierOf('same', 'gnd')], [1, 1, 1, 1]);
  // Tier 2 holds reviewed matches, chains and near matches.
  assert.deepEqual([tierOf('same', 'fr-topic'), tierOf('close', 'fr-topic'), tierOf('close', 'gnd'), tierOf('derived_2hop', 'gemet')], [2, 2, 2, 2]);
  assert.equal(tierOf('same', 'gao-topic'), 2);
  assert.equal(tierOf('same', 'crs-subject'), 2);
  assert.deepEqual([tierOf('words', 'nasa'), tierOf('words', 'fr-topic'), tierOf('words', 'gao-topic')], [3, 3, 3]);
  assert.equal(GRADE.same, 'Same concept');
  assert.equal(GRADE.close, 'Nearly the same — not asserted identical');
  assert.equal(WORDS_ONLY, 'Same words only — not stated by either publisher; excluded from connections and regulation counts');
});

test('the Education idea credits the GAO review before, after and without loaded sources', async (t) => {
  const server = await createServer({
    root: fileURLToPath(new URL('./', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const { memberAttribution } = await server.ssrLoadModule('/src/idea.tsx') as typeof import('./src/idea.tsx');
  const { listOf, start: load } = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  const lists = [
    { slug: 'lcsh', publisher: 'Library of Congress' },
    { slug: 'gao-topic', publisher: 'Government Accountability Office' },
  ];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ format: 3, avgLength: 1, version: 'fixture', lists }));
  await load();
  // Wave 4B candidate lcsh-04-r13-d matches these records.
  const heading = listOf('lcsh/sh85040989');
  const member: Member = [1, 'education', 'Education', 'close'];
  const review = 'Matched by RefSpec AI reviewers';
  assert.equal(memberAttribution(member, heading, { state: 'ready', value: null }), review);
  assert.equal(memberAttribution(member, heading, { state: 'wait' }), review);
  assert.equal(memberAttribution(member, heading, { state: 'failed' }), review);
  const resolved = new Map<string, Source[]>([
    ['close gao-topic/education', [['review', 'RefSpec, blind cross-model', '2026-12-29']]],
  ]);
  assert.equal(memberAttribution(member, heading, { state: 'ready', value: resolved }),
    'Matched by independent AI reviewers from different providers, Dec 29, 2026');
  assert.equal(memberAttribution([1, 'education', 'Education', 'words'], heading, { state: 'wait' }), '');
});

test('a stated match names who says so and which of the two lists they publish', () => {
  const sides: [string, string][] = [['Library of Congress', 'this list'], ['Publications Office of the European Union', 'the other list']];
  assert.equal(attested(['stated', 'Library of Congress', '2026-08-15'], sides), 'Library of Congress, which publishes this list, says so, Aug 15, 2026');
  assert.equal(attested(['stated', 'Publications Office of the European Union', '2026-08-06'], sides),
    'Publications Office of the European Union, which publishes the other list, says so, Aug 6, 2026');
  assert.equal(attested(['stated', 'Galter Library, Northwestern University', '2026-08-15'], sides),
    'Galter Library, Northwestern University, which publishes neither, says so, Aug 15, 2026');
  assert.equal(attested(['stated', 'Library of Congress', '2026-08-15'], [['Library of Congress', 'this list'], ['Library of Congress', 'the other list']]),
    'Library of Congress, which publishes both lists, says so, Aug 15, 2026');
  // A review or a rule speaks from neither side, and keeps the words that say what it is.
  assert.equal(attested(['review', 'RefSpec, blind', '2026-12-26'], sides), 'Matched by RefSpec AI reviewers who worked apart, Dec 26, 2026');
  assert.equal(attested(['review', 'RefSpec, blind cross-model', '2026-12-29'], sides),
    'Matched by independent AI reviewers from different providers, Dec 29, 2026');
  assert.equal(attested(['rule', 'Both lists use the same words, apart from case and punctuation.', '2026-12-26'], sides),
    'Worked out by a rule: both lists use the same words, apart from case and punctuation');
  assert.equal(attested(['review', 'Library of Congress', '2026-12-26'], sides), 'Decided by RefSpec, Dec 26, 2026');
});

test('a connection starts from a Federal Register topic, never from a library heading alone', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({ format: 3, avgLength: 1, version: 'fixture', lists: [{ slug: 'lcsh' }, { slug: 'fr-topic' }, { slug: 'nasa' }] }));
  await start();
  const heading: Idea = { k: 'lcsh/a', n: 'Taxation', m: [[0, 'a', 'Taxation', '']] };
  assert.equal(connectStart(heading), undefined);
  // Neither its neighbors, nor topics to try, nor a record that only shares its words gives it an address of its own.
  const beside: Idea = { ...heading, m: [...heading.m, [2, 'n', 'Taxation', 'words'], [1, 'mint', 'Taxation', 'words']], o: [['up', 'Finance', 9]], nr: [['lcsh/b', 'Income tax', 73, 'v']] };
  assert.equal(connectStart(beside), undefined);
  // A matched topic is a real address even while no regulation is filed under it.
  const matched: Idea = { ...heading, m: [...heading.m, [1, 'taxes', 'Taxes', 'close'], [1, 'duty', 'Customs duties', 'same']] };
  assert.deepEqual(connectStart({ ...matched, t: [] }), ['fr-topic/duty', 'Customs duties']);
  assert.deepEqual(connectStart({ ...matched, m: matched.m.slice(0, 2) }), ['fr-topic/taxes', 'Taxes']);
  // With regulations, the topic that holds the most. The thesaurus can send a name to a topic that is no member.
  assert.deepEqual(connectStart({ ...matched, t: [['few', 'Excise taxes', 4], ['most', 'Taxes', 39], ['sent', 'Revenue', 12, 1]] }), ['fr-topic/most', 'Taxes']);
  assert.deepEqual(connectStart({ ...heading, t: [['sent', 'Immunization', 10, 1]] }), ['fr-topic/sent', 'Immunization']);
});

test('a topic to try is listed only once when a narrower lead has the same name', () => {
  const o: Topic[] = [['a', 'Herbicides', 2], ['b', 'Chemicals', 75]];
  assert.deepEqual(otherTopics({ o, nr: [['lcsh/a', 'herbicides', 2, 'v']] }), [o[1]]);
  assert.deepEqual(otherTopics({ o }), o);
  assert.deepEqual(otherTopics({ nr: [['lcsh/c', 'Herbicides', 2, 'v']] }), []);
});

test('uscStateText distinguishes repealed, transferred, omitted, and renumbered sections', () => {
  assert.equal(uscStateText('current'), 'It is in the current U.S. Code.');
  assert.match(uscStateText('renumbered'), /renumbered/i);
  assert.match(uscStateText('transferred'), /transferred/i);
  assert.match(uscStateText('omitted'), /omitted/i);
  assert.match(uscStateText('repealed'), /repealed/i);
  assert.match(uscStateText('vacant'), /vacant/i);
  assert.match(uscStateText('reserved'), /reserved/i);
  assert.match(uscStateText('gone'), /not in force/i);
});

test('sectionsOf tells a range or a list from one section with a hyphen', () => {
  for (const one of ['5', '603(a)', '498c-5', '6(c)-(g)', '201(d), (e)', '1601-1']) assert.equal(sectionsOf(one), `Section ${one}`);
  for (const some of ['101-105', '302(b)-304', '303, 304', '101 to 105']) assert.equal(sectionsOf(some), `Sections ${some}`);
});

test('matchDirection names a direction only when a review or the headings settle it', () => {
  assert.equal(matchDirection('wider', [['review', 'RefSpec, blind', '2026-12-26']]), 'broader');
  assert.equal(matchDirection('tighter', [['review', 'RefSpec, blind', '2026-12-26']]), 'narrower');
  assert.equal(matchDirection('wider', [['stated', 'Library of Congress', '2026-01-01']]), null);
  assert.equal(matchDirection('tighter', [['stated', 'Library of Congress', '2026-01-01']]), null);
  const worded = ['rule', 'The heading with the extra subdivision is the narrower one.', '2026-08-15'] as const;
  assert.equal(matchDirection('tighter', [['stated', 'Library of Congress', '2026-08-15'], [...worded]]), 'narrower');
  assert.equal(matchDirection('wider', [['stated', 'Library of Congress', '2026-08-15'], [...worded]]), 'broader');
  assert.equal(matchDirection('close', [['stated', 'Library of Congress', '2026-01-01']]), 'nearly the same');
});

test('Read page ignores Federal Register boilerplate words like dates, agency, relies, and bars', () => {
  // Mirror the real idea index, which stores folded (singularized) keys.
  const rawIdeas = ['dates', 'agency', 'relies', 'bars', 'food labeling'];
  const index = new Map(rawIdeas.map((label, i) => [fold(label), i]));
  assert.equal(fold('relies'), 'rely');
  assert.equal(fold('dates'), 'date');
  assert.equal(fold('bars'), 'bar');
  assert.equal(fold('agency'), 'agency');
  const runs = split('DATES: The Agency relies on Pub. L. 101-535 regarding bars and food labeling.', (name) => index.get(name));
  const matched = runs.filter((r) => r.idea !== undefined).map((r) => rawIdeas[r.idea!]);
  assert.deepEqual(matched, ['food labeling']);
});

test('namedLawLinks normalizes unbalanced and balanced subsection refs into valid usc links', () => {
  assert.deepEqual(
    namedLawLinks([
      ['Ted Stevens Olympic and Amateur Sports Act', [['36', '220501(a']]],
      ['Department of Agriculture Organic Act', [['7', '2201)'], ['7', '2201']]],
      ['Anti-Deficiency Act', [['31', 'note']]],
      ['Freedom of Information Act', [['5', '552']]],
    ]),
    [
      ['usc/36-220501', '36 U.S.C. § 220501(a)'],
      ['usc/7-2201', '7 U.S.C. § 2201'],
      ['usc/5-552', '5 U.S.C. § 552'],
    ],
  );
  assert.deepEqual(
    namedLawLinks([['Ted Stevens Olympic and Amateur Sports Act', [['36', '220501(a)']]]]),
    [['usc/36-220501', '36 U.S.C. § 220501(a)']],
  );
});

test('split Idea keys keep translations out of the reader and preserve EuroVoc and path bridges', async (t) => {
  const coffee: Idea = {
    k: 'lcsh/sh85027699', n: 'Coffee',
    m: [[0, 'sh85027699', 'Coffee', ''], [1, '4029189-3', 'Kaffee', 'close'], [2, 'drink', 'Coffee drink', 'derived_2hop']],
    d: ['The prepared beverage.', 2, 'Coffee drink'], w: [['lcsh/beverages', 'Beverages', 'Hot drinks']],
  };
  function shard(...names: string[]) {
    const rows = names.map((name) => [...place(name), 0]).sort((a, b) => a[0] - b[0]);
    return new Uint32Array(rows.flat()).buffer;
  }
  const files = new Map([
    ['k/0', shard('=coffee', coffee.k)], ['kf/0', shard('~kaffee')],
    ['0', new TextEncoder().encode(JSON.stringify([coffee])).buffer],
  ]);
  const requests: string[] = [];
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({
      format: 3, avgLength: 1, version: 'fixture', firsts: [0], ideas: { at: 'ideas', keyFiles: 1, foreignKeyFiles: 1, perFile: 64 },
      lists: [{ slug: 'lcsh', collection: 'subjects' }, { slug: 'gnd', collection: 'world' }, { slug: 'gemet', collection: 'subjects' }, { slug: 'eurovoc', collection: 'subjects' }],
    });
    if (path.includes('/fixture/k/')) return new Response(gzipSync(new Uint8Array(shard('eurovoc/drink'))));
    if (path.endsWith('/d/0.bin')) return new Response(gzipSync(JSON.stringify([
      { l: 3, k: 'drink', n: 'Beverage', e: [['same', [], [[0, 'sh85027699', 'Coffee', 0]]]] },
    ])));
    const file = path.slice(`${DATA_BASE}fixture/ideas/`.length, -4);
    requests.push(file);
    return new Response(gzipSync(new Uint8Array(files.get(file)!)));
  });
  await start();
  // A snapshot predating graph.bin still supports saved games, with no graph fetch.
  assert.equal(await ideaGraph(), null);
  assert.equal(await solveIdeaPath(coffee.k, 'lcsh/beverages'), null);
  assert.equal(await goalDistances(coffee.k), null);
  assert.deepEqual(requests, []);
  const find = await englishNames();
  assert.equal(find('coffee'), 0);
  assert.equal(find('kaffee'), undefined);
  assert.deepEqual(requests, ['k/0']);
  assert.deepEqual(await ideaNamed('coffee'), coffee);
  assert.deepEqual(await solution([[coffee.k, coffee.n], ['lcsh/beverages', 'Beverages']]), [[coffee.k, coffee.n], ...coffee.w!]);
  assert.deepEqual(requests, ['k/0', '0']);
  assert.equal((await ideaNamed('Kaffee'))?.foreign, 'gnd');
  assert.deepEqual(requests, ['k/0', '0', 'kf/0']);

  // A direct close match must not hide the two exact links that justify this membership.
  const matches = await ideasFor({ l: 2, k: 'drink', n: 'Coffee drink', e: [
    ['close', [], [[0, 'sh85027699', 'Coffee', 0]]],
    ['same', [], [[3, 'drink', 'Beverage', 0]]],
  ] });
  assert.deepEqual(matches, [{ idea: coffee, member: coffee.m[2], bridge: ['eurovoc/drink', 'Beverage'] }]);
});

test('Treasury links describe a shared fiscal code in both directions', () => {
  for (const group of ['accounts', 'holders'] as const) {
    assert.match(GROUPS[group], /same fiscal code/);
    assert.equal(MAP_GROUPS[group], GROUPS[group]);
    assert.equal(TIES[group], 'shares a Treasury fiscal code with');
  }
});

test('only accounts bridged through SAM.gov get the attribution', () => {
  const via = samBridge({ l: 0, k: 'agency', n: 'Agency', x: { samAccounts: ['001'] } });
  assert.equal(via('accounts', [], '001'), true);
  assert.equal(via('accounts', [], '002'), false);
  assert.equal(via('holders', [['rule', 'Accounts via SAM.gov', '2026-12-05']], 'agency'), true);
  assert.equal(via('forms', [], '001'), false);
});

test('agency review text cannot be read as a Statutes page or a Code section', () => {
  const names: NonNullable<Extra['names']> = [
    ['africa command', 'partOf', 'The command is part of Defense.', [['Source', 'https://example.gov/']]],
    ['Patient Protection and Affordable Care Act', [['42', '18001']], [124, 119]],
    ['Patient Protection and Affordable Care Act', 'law/111-148'],
  ];
  assert.deepEqual(namesFor('agency', names), { agency: [names[0]], section: [], laws: [] });
  assert.deepEqual(namesFor('law', names), { agency: [], section: [], laws: [names[1]] });
  assert.deepEqual(namesFor('usc', names), { agency: [], section: [names[2]], laws: [] });
});

test('state abbreviations, ambiguous initials and section numbers do not name agencies', () => {
  const agencies = agencyMatcher([
    ['denali', 'Denali Commission', 'DC', null, 0], ['energy', 'Nuclear Energy Office', 'NE', null, 0],
    ['va', 'Veterans Affairs Department', 'VA', null, 0], ['presidio', 'Presidio Trust', 'PT', null, 0],
    ['peace', 'Peace Corps', 'PC', null, 0], ['army', 'Army Department', 'USA', null, 0],
    ['shipping', 'National Shipping Authority', 'NSA', null, 0], ['sec', 'Securities and Exchange Commission', 'SEC', null, 0],
    ['epa', 'Environmental Protection Agency', 'EPA', null, 0],
  ]);
  const text = 'DC, NE, VA, PT, PC, USA, NSA. SEC. 101, SEC 12 and SEC.103. The SEC and EPA met the Army Department and Peace Corps.';
  assert.deepEqual([...agencies(text)].map(({ start, end }) => text.slice(start, end)), ['SEC', 'EPA', 'Army Department', 'Peace Corps']);
});
