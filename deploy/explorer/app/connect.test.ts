import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gunzipSync, gzipSync } from 'node:zlib';
import type { VNode } from 'preact';
import { createServer } from 'vite';
import { CIVIC, CONNECTABLE_ROSTERS, cites, citesName, connect, linkOf, namedAuthorities, offers, openers, suggest, type Answer } from './src/connect.ts';
import { MANIFEST_FILE, listNumber, manifest, nearest, record, start, type Item } from './src/data.ts';
import { ideaOf, memberKey, solveIdeaPath, type Idea, type Topic } from './src/ideas.ts';
import { asks, meanings, tries } from './src/tries.ts';
import { ENTRIES, TIES } from './src/words.ts';
import { DATA_BASE } from './src/config.ts';

const data = process.env.EXPLORER_DATA ?? 'site-data';
const skip = existsSync(join(data, MANIFEST_FILE)) ? false : 'Set EXPLORER_DATA to built data';

before(async () => {
  if (skip) return;
  globalThis.fetch = async (path) => new Response(readFileSync(join(data, String(path).slice(DATA_BASE.length))));
  await start();
});

const EPA = 'agency/environmental-protection-agency';
const MMS = 'agency/minerals-management-service';
const WATER = 'law/95-217';
const HEALTH = 'fr-topic/019fc4eb-9000-78b8-ab06-2462919a72c4';
const ask = async (a: string, b: string) => {
  const answer = (await connect(a, b)) as Answer;
  assert.ok(answer, `${a} and ${b} exist`);
  // Whatever the answer, each step of its closest chain is a link that a record holds, and has words for the page.
  const chain = answer.found.kind === 'none' ? [] : answer.found.ways[0].chain;
  if (chain.length) assert.deepEqual([chain[0], chain.at(-1)], [a, b]);
  for (const key of chain) assert.ok(answer.names.has(key), `${key} has a name`);
  for (const [n, key] of chain.slice(1).entries()) assert.ok(TIES[(await linkOf(chain[n], key))!.link], `${chain[n]} to ${key}`);
  return answer.found;
};
const middles = (found: Answer['found']) => (found.kind === 'none' ? [] : found.ways.map((way) => way.chain.slice(1, -1).join(' ')));

async function withRecordPatch(patches: ReadonlyMap<string, (item: Item) => void>, check: () => Promise<void>) {
  const fetch = globalThis.fetch;
  globalThis.fetch = async (...args) => {
    const response = await fetch(...args);
    if (!/\/d\/\d+\.bin$/.test(String(args[0]))) return response;
    const bytes = new Uint8Array(await response.arrayBuffer());
    const rows: Item[] = JSON.parse(gunzipSync(bytes).toString());
    for (const item of rows) patches.get(`${manifest.lists[item.l].slug}/${item.k}`)?.(item);
    return new Response(new Uint8Array(gzipSync(JSON.stringify(rows))));
  };
  try {
    await start();
    await check();
  } finally {
    globalThis.fetch = fetch;
    await start();
  }
}

test('a regulation ties an agency, a law and a subject to each other', { skip }, async () => {
  for (const [a, b, part] of [[EPA, WATER, 'cfr/40-136'], ['law/111-148', HEALTH, 'cfr/45-155'], [EPA, 'fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327', 'cfr/40-112']]) {
    const found = await ask(a, b);
    assert.equal(found.kind, 'regulations');
    assert.ok(middles(found).some((middle) => middle.split(' ').includes(part)), `${a} to ${b} through ${part}`);
    assert.equal(middles(await ask(b, a)).length, middles(found).length, 'the order does not matter');
  }
});

test('a department reaches the rules of its offices', { skip }, async () => {
  const [first] = middles(await ask('agency/agriculture-department', 'law/101-147'));
  assert.match(first, /^agency\/food-and-nutrition-administration cfr\/7-\d+ usc\/42-/);
});

test('direct links, shared subjects and agency changes come without a regulation between', { skip }, async () => {
  assert.equal((await ask('usc/42-18001', 'law/111-148')).kind, 'direct');
  assert.equal((await ask('cfr/40-112', EPA)).kind, 'direct');
  assert.ok(middles(await ask('cfr/40-112', 'cfr/33-155')).includes('fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327'));
  const past = await ask(MMS, 'agency/marine-minerals-administration');
  assert.equal(past.kind, 'changes');
  assert.equal(middles(past)[0].split(' ').length, 2);
  assert.equal((await ask('agency/marine-minerals-administration', MMS)).kind, 'changes');
  // This one still publishes while its work moves.
  const [ocean, minerals] = ['agency/ocean-energy-management-bureau', 'agency/marine-minerals-administration'];
  assert.equal((await linkOf(ocean, minerals))!.link, 'handing');
  // Two of the Federal Register's older subjects meet in a library heading that no regulation is filed under.
  assert.equal((await ask('fr-thesaurus/0195eea5-d400-7ae3-9265-20127a4349ef', 'fr-thesaurus/0195eea5-d400-7bbd-b9fb-d158861fa09a')).kind, 'shared');
});

test('a subject in another list leads through the Federal Register’s own', { skip }, async () => {
  const [coffee] = await suggest('coffee');
  const topic = `fr-topic/${coffee.local}`;
  assert.equal(manifest.lists[coffee.list].slug, 'fr-topic');
  assert.equal((await ask('lcsh/sh85027699', topic)).kind, 'direct');
  const found = await ask('lcsh/sh85027699', 'agency/agriculture-department');
  assert.ok(found.kind === 'regulations' && found.ways[0].chain[1] === topic);
});

test('no link says so, and names what followed an agency that is gone', { skip }, async () => {
  const none = await ask('law/111-148', 'agency/minerals-management-service');
  assert.ok(none.kind === 'none');
  const loose = await ask('law/111-148', EPA);
  assert.ok(loose.kind === 'range' || loose.kind === 'none' && loose.counts.every((count) => count > 0));
  const gone = await ask(MMS, WATER);
  assert.ok(gone.kind === 'none' && gone.counts[0] === 0 && gone.latest[0].length > 0);
  assert.equal(await connect(EPA, 'law/0-0'), null);
});

test('a law goes by its own first name, and leads only through text that is still there', { skip }, async () => {
  assert.equal((await record('law/1935-ch531'))!.n, 'Social Security Act');
  assert.equal((await record('law/1944-ch373'))!.n, 'Public Health Service Act');
  // Agriculture appropriations came first in this omnibus, but the whole law has a name of its own.
  assert.match((await record('law/105-277'))!.n, /^Omnibus Consolidated and Emergency/);
  // Secretary's Order 9-83 is not 29 U.S.C. 9 to 83.
  const osha = (await record('cfr/29-1910'))!;
  const cited = osha.e!.filter(([group]) => group === 'authority' || group === 'spans').flatMap(([, , all]) => all.map((n) => n[1]));
  assert.ok(cited.includes('29-655') && !cited.some((n) => /^29-(1|3|4|5|6|7|8|9|\d\d)$/.test(n)), cited.join(' '));
  assert.deepEqual(await cites((await record('law/1789-ch1'))!), [0, 0]);
});

test('a law’s own count takes in the sections that many departments cite', { skip }, async () => {
  // This one amended 5 U.S.C. 552a on privacy, which the finder leaves out as too common, and says so.
  const [named] = await cites((await record('law/100-503'))!);
  assert.ok(named > 100, String(named));
  const none = await ask('law/85-619', 'law/100-503');
  assert.ok(none.kind === 'none');
  assert.deepEqual(none.common, [['usc/5-301'], ['usc/5-552a']]);
});

test('a law known only by name counts the regulations that cite the name apart from those that cite its section', { skip }, async () => {
  const counts = async (law: string) => citesName((await record(`law/${law}`))!);
  const [name, section] = await counts('freedom-of-information-act');
  assert.ok(name > 0 && name < 20 && section > 200, `${name} and ${section}`);
  assert.equal((await counts('privacy-act'))[0], 1);
  for (const law of ['paperwork-reduction-act', 'national-aeronautics-and-space-act', 'department-of-agriculture-organic-act', 'presidential-primary-matching-payment-account-act']) {
    const [none, some] = await counts(law);
    assert.ok(none === 0 && some > 0, `${law}: ${none} and ${some}`);
  }
});

test('a law’s name alone, and a law that wrote only a common section, lead to an agency’s rules', { skip }, async () => {
  // The House lists the Freedom of Information Act only as a name for 5 U.S.C. 552.
  assert.equal((await linkOf('law/freedom-of-information-act', 'usc/5-552'))!.link, 'named');
  for (const law of ['law/freedom-of-information-act', 'law/93-579']) assert.equal((await ask(law, 'agency/justice-department')).kind, 'regulations', law);
});

test('an office inside a department, and an agency’s code, lead to each other', { skip }, async () => {
  const office = await ask('agency/commerce-department', 'agency/first-responder-network-authority');
  assert.ok(office.kind === 'inside' && office.outer === 'agency/commerce-department');
  assert.equal((await ask('regsgov/MMS', 'agency/marine-minerals-administration')).kind, 'changes');
});

test('the connection finder offers rosters after exact civic matches', { skip }, async () => {
  assert.deepEqual(CIVIC, new Set(['agency', 'cfr', 'fr-topic', 'law', 'usc', 'eo']));
  assert.equal(CIVIC.has('omb-form'), false);
  assert.equal(CIVIC.has('sam-org'), false);
  assert.deepEqual(CONNECTABLE_ROSTERS, new Set(['ecfr-agency', 'omb-form', 'regsgov', 'sam-org', 'opm-agency', 'treasury-account']));
  const keys = (await suggest('EPA')).map(({ list, local }) => `${manifest.lists[list].slug}/${local}`);
  assert.equal(keys[0], EPA);
  assert.ok(keys.indexOf('regsgov/EPA') > 0, keys.join(', '));
});

test('a form reaches the agency that runs it', { skip }, async () => {
  const answer = await connect('omb-form/0920-1198', WATER);
  assert.equal(answer?.a.at, 'agency/centers-for-disease-control-and-prevention');
  assert.equal(answer?.a.through?.link, 'runby');
});

test('a Treasury account uses an agency holder only when the agency is unique', { skip }, async () => {
  const account = 'treasury-account/047X0108';
  const answer = await connect(account, WATER);
  assert.equal(answer?.a.at, 'agency/general-services-administration');
  assert.equal(answer?.a.through?.link, 'holders');

  await withRecordPatch(new Map([[account, (item) => {
    const holders = item.e!.find(([group, , neighbors]) =>
      group === 'holders' && neighbors.some(([list]) => list === listNumber('agency')))!;
    holders[2].push([listNumber('agency'), 'environmental-protection-agency', 'Environmental Protection Agency', 'EPA']);
  }]]), async () => {
    const ambiguous = await connect(account, WATER);
    assert.equal(ambiguous?.a.near.filter((link) => link.link === 'holders' && link.key.startsWith('agency/')).length, 2);
    assert.equal(ambiguous?.a.at, account);
    assert.equal(ambiguous?.a.through, undefined);
  });
});

test('a roster parent is never treated as an agency identity', { skip }, async () => {
  const roster = 'opm-agency/HS';
  const parent = 'agency/homeland-security-department';
  assert.equal((await connect(roster, WATER))?.a.through?.link, 'same');
  await withRecordPatch(new Map([[roster, (item) => {
    item.n = 'Cybersecurity and Infrastructure Security Agency';
    item.e = [['parent', [], [[listNumber('agency'), parent.slice(7), 'Homeland Security Department', 'DHS']]]];
  }]]), async () => {
    const answer = (await connect(roster, WATER))!;
    assert.ok(answer.a.near.some(({ key, link }) => key === parent && link === 'parent'));
    assert.equal(answer.a.at, roster);
    assert.equal(answer.a.through, undefined);
  });
});

test('form and fiscal links keep their direction when read from the agency', { skip }, async () => {
  const form = 'omb-form/2040-0226';
  const account = 'treasury-account/047X0108';
  const gsa = 'agency/general-services-administration';
  const strip = (group: 'forms' | 'accounts') => (item: Item) => {
    item.e = item.e?.filter(([link]) => link !== group);
  };
  await withRecordPatch(new Map([[EPA, strip('forms')], [gsa, strip('accounts')]]), async () => {
    assert.equal((await linkOf(form, EPA))?.link, 'runby');
    assert.equal((await linkOf(EPA, form))?.link, 'forms');
    assert.equal((await linkOf(account, gsa))?.link, 'holders');
    assert.equal((await linkOf(gsa, account))?.link, 'accounts');
  });
});

test('Connect renders regulation counts for the resolved agency and explains why it is shown', { skip }, async (t) => {
  const server = await createServer({
    root: fileURLToPath(new URL('./', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const { ConnectionSummary } = await server.ssrLoadModule('/src/connected.tsx') as typeof import('./src/connected.tsx');
  const textOf = (node: unknown): string => {
    if (typeof node === 'string') return node;
    if (Array.isArray(node)) return node.map(textOf).join(' ');
    return node && typeof node === 'object' && 'props' in node ? textOf((node as VNode<{ children?: unknown }>).props.children) : '';
  };
  const form = (await connect('omb-form/2040-0226', WATER))!;
  assert.equal(form.a.through?.link, 'runby');
  const formText = textOf(ConnectionSummary({ answer: form, named: namedAuthorities(form) }));
  assert.match(formText, /^The Environmental Protection Agency writes 106 regulations/);
  assert.match(formText, /Form filed by Environmental Protection Agency\./);
  assert.ok(!formText.includes(form.a.item.n));

  const account = (await connect('treasury-account/047X0108', 'law/104-316'))!;
  assert.equal(account.a.through?.link, 'holders');
  const accountText = textOf(ConnectionSummary({ answer: account, named: namedAuthorities(account) }));
  assert.match(accountText, /^The General Services Administration writes 36 regulations/);
  assert.match(accountText, /Fiscal account code associated with General Services Administration \(shared code does not establish program administration\)\./);
  assert.ok(!accountText.includes(account.a.item.n));
});

test('a law leads on through a title that was rewritten', { skip }, async () => {
  // 49 U.S.C. 1680 became 49 U.S.C. 60108 in one piece.
  const safety = (await record('law/96-129'))!;
  assert.ok(safety.x!.moved!.some(([local, , old, parts]) => local === '49-60108' && old === '49 U.S.C. § 1680' && parts === 1));
  assert.equal((await ask('law/96-129', 'cfr/49-192')).kind, 'regulations');
  // 49 U.S.C. 1374 was split six ways, so the disability rules may rest on this law, and the site says no more.
  assert.equal((await ask('law/99-435', 'cfr/14-382')).kind, 'range');
  // The Miller Act of 1935 wrote 40 U.S.C. 270b, which is 40 U.S.C. 3133 since 2002. A section goes by its heading.
  const miller = (await record('law/1935-ch642'))!.x!.moved!.find(([local]) => local === '40-3133')!;
  assert.deepEqual(miller.slice(2), ['40 U.S.C. § 270b', 1, (await record('usc/40-3133'))!.n]);
  assert.equal(miller[4], '40 U.S.C. § 3133: Rights of persons furnishing labor or material');
});

test('what to pick next really connects, and the surprises come from elsewhere', { skip }, async () => {
  assert.equal((await openers()).length, 6);
  for (const key of [EPA, 'agency/food-and-drug-administration', 'agency/national-park-service', 'law/111-148', HEALTH]) {
    const { strong, odd } = await offers(key);
    assert.ok(strong.length >= 3 && odd.length >= 2, `${key} has ${strong.length} and ${odd.length}`);
    for (const { key: other, count } of [...strong, ...odd]) {
      const found = await ask(key, other);
      assert.ok(found.kind === 'regulations' && found.ways.length === count, `${key} and ${other}: ${found.kind}, ${count}`);
    }
  }
  assert.ok((await offers('agency/food-and-drug-administration')).odd.some(({ name, through }) => name === 'Air carriers' && through === 'Interstate conveyance sanitation'));
});

test('typing finds the record people mean first', { skip }, async () => {
  const want = { 'Department of Energy': 'agency/energy-department', HIPAA: 'law/104-191', EPA, obamacare: 'law/111-148', 'health insurance': HEALTH, '40 cfr 112': 'cfr/40-112', '42 usc 18001': 'usc/42-18001', jazz: 'lcsh/sh85069833' };
  for (const [text, key] of Object.entries(want)) {
    const [first] = await suggest(text);
    assert.equal(`${manifest.lists[first.list].slug}/${first.local}`, key, text);
  }
});

test('every step of every way is a link, also when two laws wrote the same section', { skip }, async () => {
  const answer = (await connect('law/111-148', 'law/105-115'))!;
  assert.ok(answer.found.kind === 'regulations');
  const chains = answer.found.ways.map(({ chain }) => chain);
  assert.ok(chains.some((chain) => new Set(chain).size < chain.length));
  for (const chain of chains) for (const [n, key] of chain.slice(1).entries()) assert.ok(await linkOf(chain[n], key), chain.join(' '));
});

test('a citation joins the two records it stands between, and no others', { skip }, async () => {
  const direct = await connect('usc/42-12133', 'usc/2-1331');
  assert.equal(direct!.found.kind, 'direct');
  assert.equal((await linkOf('usc/42-12133', 'usc/2-1331'))!.link, 'citedby');
  assert.equal((await connect('cfr/10-1014', 'cfr/28-14'))!.found.kind, 'direct');
  // Both of these cite 5 U.S.C. 552, and that alone says nothing.
  const [first, second] = (await record('usc/5-552'))!.e!.filter(([group]) => group === 'citedby').flatMap(([, , all]) => [all[0], all.at(-1)!]);
  const { found } = (await connect(`usc/${first[1]}`, `usc/${second[1]}`))!;
  assert.ok(found.kind === 'none' || !found.ways.some(({ chain }) => chain.includes('usc/5-552')));
});

/** Pairs picked blindly should seldom connect. If many do, a connection has stopped meaning anything. */
test('few random pairs connect', { skip }, async () => {
  const { ties } = await import('./src/connect.ts');
  const all = await ties();
  const of = (slug: string) => [...all.near.keys()].filter((key) => key.startsWith(`${slug}/`));
  const [agencies, laws] = [of('agency'), of('law')];
  let hits = 0;
  for (let i = 0; i < 200; i++) if ((await connect(agencies[(i * 37) % agencies.length], laws[(i * 101) % laws.length]))!.found.kind !== 'none') hits++;
  assert.ok(hits < 20, `${hits} of 200`);
});

test('a foreign heading follows its actual close and reviewed links, while NASA’s same word gives no route', { skip }, async () => {
  const department = 'agency/agriculture-department';
  const coffee = 'lcsh/sh85027699';
  const german = 'gnd/4029189-3';
  const answer = (await connect(german, department))!;
  assert.equal(answer.found.kind, 'regulations');
  const chain = answer.found.ways[0].chain;
  assert.deepEqual(chain.slice(0, 3), [german, coffee, 'fr-topic/019fc4eb-9000-7167-b218-b2b4ce47dc6c']);
  assert.equal((await linkOf(german, coffee))?.link, 'close');
  assert.ok((await linkOf(coffee, chain[2]))?.sources.some(([kind]) => kind === 'review'));
  const backwards = await ask(department, german);
  assert.equal(backwards.kind, 'regulations');
  assert.equal((await connect('nasa/40584', department))?.a.at, 'nasa/40584');
});

test('the route preserves the reviewed close step to Emergency preparedness', { skip }, async () => {
  const topic = 'fr-topic/019fc4eb-9000-7698-bfa5-34d6508aee4c';
  const answer = (await connect('mesh/D004189', topic))!;
  assert.equal(answer.a.at, topic);
  const link = await linkOf('lcsh/sh91000441', topic);
  assert.equal(link?.link, 'close');
  assert.ok(link?.sources.some(([kind]) => kind === 'review'));
});

test('a topic with no in-force part still connects to its published world heading', { skip }, async () => {
  const topic = 'fr-topic/019fc4eb-9000-733e-a7ee-ffb6fa6a9972';
  const match = await ask('nalt/126792', topic);
  assert.equal(match.kind, 'direct');
  assert.deepEqual(match.ways[0].chain, ['nalt/126792', 'lcsh/sh85076084', topic]);
});

test('shared authorities require named links, even when a range also overlaps', { skip }, async () => {
  // 10 CFR 1707 cites 44 U.S.C. 3101-3107, 3301-3303a, 3308-3314.
  // 36 CFR 1236 explicitly names 3101, 3102, 3105, 3301, 3302 and 3312.
  for (const [a, b] of [['cfr/10-1707', 'cfr/36-1236'], ['cfr/36-1236', 'cfr/10-1707']]) {
    const answer = (await connect(a, b))!;
    assert.equal(answer.found.kind, 'shared');
    assert.deepEqual(namedAuthorities(answer), new Set(['usc/44-3301', 'usc/44-3101']));
    assert.ok(!middles(answer.found).includes('usc/44-3302'));
  }
  const named = (await connect('law/96-129', 'cfr/49-192'))!;
  assert.deepEqual(namedAuthorities(named), new Set(['usc/49-60101']));
  // 10 CFR 1040 cites 20 U.S.C. 1681-1688 as a range, while P.L. 92-318 wrote 20 U.S.C. 1684.
  const range = (await connect('law/92-318', 'cfr/10-1040'))!;
  assert.equal(range.found.kind, 'range');
  assert.ok(middles(range.found).includes('usc/20-1684'));
  assert.equal(namedAuthorities(range).size, 0);
});

test('the front page and the connection page state the ties between the EPA and the Clean Water Act', { skip }, async () => {
  const found = await ask(EPA, WATER);
  assert.ok(found.kind === 'regulations');
  // These numbers are printed in ui.tsx and connected.tsx.
  assert.deepEqual([found.ways.length, found.cited], [106, 30]);
});

test('everyday words lead to subjects and to regulations that use another word', { skip }, async () => {
  const names = (topics: Topic[] = []) => topics.map(([, name]) => name);
  const found = async (text: string) => {
    const { idea, second } = await meanings(text);
    return [names(idea?.t), names(second?.t), names(idea?.o), (idea?.p ?? []).map(([part]) => part)];
  };
  assert.deepEqual(await found('dogs'), [[], [], ['Pets', 'Animals'], []]);
  assert.deepEqual((await found('vaccines')).slice(0, 3), [['Immunization'], [], []]);
  assert.deepEqual((await found('salt'))[2], ['Chemicals']);
  assert.deepEqual((await found('hearing aids'))[2], ['Medical devices']);
  assert.deepEqual((await found('chicken'))[2], ['Poultry and poultry products']);
  assert.deepEqual((await found('allergies'))[2], ['Diseases']);
  assert.ok((await found('drones'))[3].includes('14-107'));
  assert.deepEqual((await found('baby formula'))[3].sort(), ['21-106', '21-107']);
  assert.deepEqual((await found('food stamps'))[0], ['Supplemental Nutrition Assistance Program']);
  assert.deepEqual((await found('kids'))[0], ['Infants and children']);
  // Medicine is a field first, and it has no regulations. It is also another name for drugs.
  assert.deepEqual((await found('medicine')).slice(0, 3), [[], ['Drugs'], []]);
  assert.deepEqual((await found('electricity'))[2], []);
  // Not the German for day.
  assert.deepEqual((await found('tag')).flat(), []);
  assert.deepEqual((await found('zzzz')).flat(), []);
});

test('a search that finds nothing offers another form, a spelling or a longer name, and never a word out of a question', { skip }, async () => {
  assert.deepEqual(await tries('evicted', true), ['eviction']);
  assert.deepEqual(await tries('matress', true), ['mattress']);
  for (const [text, name] of [['do food stamps cover pizza', 'food stamps'], ['is raw milk legal', 'raw milk'], ['do I need a license for hearing aids', 'hearing aids']]) {
    assert.deepEqual(await tries(text, true), [name]);
  }
  for (const text of ['can my boss fire me', 'who checks my elevator', 'can I bring my dog on a plane', 'can I keep bees in my yard', 'feed the deer behind my house',
    'do tattoo artists need a license', 'are sunscreens safe for babies', 'keep bees at home please', 'is popcorn regulated', 'why is gas so expensive',
    'is it illegal to rip the tag off my mattress', 'can my landlord evict me', 'how much sugar can be in cereal']) {
    assert.deepEqual(await tries(text, true), [], text);
    assert.ok(asks(text), text);
  }
  // Half of a name means something else, and the same word again would lead back here.
  for (const text of ['hearing aids', 'hot dog', 'car seat', 'expensive', 'salt', 'perfume', 'perfumes', 'email']) {
    assert.deepEqual(await tries(text, true), [], text);
    assert.ok(!asks(text), text);
  }
  // The page gives these two as examples.
  for (const text of ['popcorn', 'toys']) assert.ok((await meanings(text)).idea?.t, text);
  assert.equal(await nearest('restaraunt'), 'restaurant');
  assert.ok(!(await meanings('household appliances')).idea!.p);
  assert.deepEqual(await tries('zzqx', false), []);
});

test('rollup leads to direct narrower ideas with qualifying topics and preserves their page counts', { skip }, async () => {
  const found = async (text: string) => (await meanings(text)).idea!;
  const names = (idea: Idea) => (idea.nr ?? []).map(([, name]) => name);
  for (const [text, ...below] of [
    ['income', 'Wages', 'Pensions'], ['human rights', 'Consumer protection'], ['economics', 'Investments'],
  ]) {
    const idea = await found(text);
    assert.equal(idea.r, undefined, `${text} has no regulations of its own`);
    for (const name of below) assert.ok(names(idea).includes(name), `${text} leads down to ${name}`);
    for (const [key, name, count, dir] of idea.nr!) {
      const child = (await ideaOf(key))!;
      assert.equal(dir, 'v');
      assert.ok(idea.v!.some(([k, , via]) => k === key && via === undefined));
      assert.deepEqual([child.n, child.r], [name, count]);
    }
  }
  // Insurance is below Economics only through a heading that is no idea here. Such a link leads from salt to gemstones.
  const economics = await found('economics');
  assert.ok(economics.v!.some(([, name, via]) => name === 'Insurance' && via));
  assert.ok(!names(economics).includes('Insurance'));
  for (const [subject, parent] of [['traffic safety', 'Transportation, Automotive'], ['salt', 'Chemicals'], ['vaccines', 'Biologicals'], ['minimum wage', 'Wages']]) {
    const idea = await found(subject);
    assert.ok(idea.w!.some(([, name, via]) => name === parent && via === undefined));
    assert.ok(!names(idea).includes(parent));
  }
  const alkali = (await ideaOf('lcsh/sh85003587'))!;
  const sodium = (await ideaOf('lcsh/sh85124249'))!;
  assert.deepEqual(alkali.v?.find(([key]) => key === sodium.k), [sodium.k, 'Sodium']);
  assert.equal(sodium.r, 1);
  assert.deepEqual(sodium.m.filter(([i]) => manifest.lists[i].slug === 'fr-topic').map((m) => m.slice(2)), [['Sodium', 'close']]);
  assert.deepEqual(names(alkali), ['Potassium']);
  const gasoline = (await ideaOf('lcsh/sh85053418'))!;
  assert.ok(gasoline.s?.some(([, name]) => name === 'Fuel additives'));
  // Both children count the Wine topic on their own pages. The same-concept match qualifies as a lead.
  const drinks = await found('alcoholic beverages');
  const twins = ['Wine', 'Wine and wine making'];
  assert.ok(twins.every((name) => drinks.v!.some(([, other, via]) => other === name && !via)));
  const [wine, making] = await Promise.all(twins.map(found));
  assert.ok(wine.t!.length === 1 && wine.r === making.r);
  assert.deepEqual(wine.t, making.t);
  assert.deepEqual(names(drinks).filter((name) => twins.includes(name)), ['Wine']);
});

test('a near match keeps Cacao apart from Cocoa and Chocolate, as the path page says', { skip }, async () => {
  const [cacao, cocoa, chocolate] = (await Promise.all(['lcsh/sh85018593', 'lcsh/sh85027619', 'lcsh/sh85024603'].map(ideaOf))).map((idea) => idea!);
  // "No list links the two directly."
  const beside = (idea: Idea) => [idea.w, idea.v, idea.s].flatMap((group) => group ?? []).map(([key]) => key);
  assert.ok(!beside(cacao).includes(chocolate.k) && !beside(chocolate).includes(cacao.k));
  assert.ok((await solveIdeaPath(cacao.k, chocolate.k))!.length > 2);
  // "The Library of Congress does link Spanish and Italian headings spelled “Cacao” to Cocoa, the product, as nearly the same."
  const spelled = cocoa.m.filter((m) => m[3] === 'close' && m[2] === 'Cacao');
  assert.deepEqual(spelled.map((m) => manifest.lists[m[0]].slug).sort(), ['bncf', 'bne']);
  for (const member of spelled) {
    const link = (await linkOf(cocoa.k, memberKey(member)))!;
    assert.deepEqual([link.link, link.sources.map(([kind, who]) => `${kind} ${who}`)], ['close', ['stated Library of Congress']]);
  }
  // "That does not make the tree the product." No record stands behind both, and neither is beside the other.
  const records = new Set(cacao.m.map(memberKey));
  assert.ok(cocoa.m.every((m) => !records.has(memberKey(m))));
  assert.ok(!beside(cacao).includes(cocoa.k) && !beside(cocoa).includes(cacao.k));
});

test('grouped near matches can omit published matches, and sharing one can coexist with a direct edge', { skip }, async () => {
  const flood = (await ideaOf('lcsh/sh85066907'))!;
  assert.ok(flood.m.every((m) => m[3] !== 'close'));
  assert.ok((await record(flood.k))?.e?.some(([group, , links]) =>
    group === 'close' && links.some(([, , label]) => label === 'Insurance, Flood')));

  const family = (await ideaOf('lcsh/sh85098508'))!;
  const sparrows = (await ideaOf('lcsh/sh85126325'))!;
  for (const idea of [family, sparrows]) {
    assert.ok(idea.m.some((m) => m[3] === 'close' && memberKey(m) === 'bne/XX531333'));
  }
  assert.deepEqual(family.w?.find(([key]) => key === sparrows.k), [sparrows.k, 'Sparrows']);
  assert.deepEqual(await solveIdeaPath(family.k, sparrows.k), [[family.k, family.n], [sparrows.k, sparrows.n]]);
});

test('the front page’s questions each have an answer', { skip }, async () => {
  assert.equal(ENTRIES.length, 4);
  for (const [question, href] of ENTRIES) {
    const at = new URL(href, 'https://refspec.example');
    const get = (name: string) => at.searchParams.get(name)!;
    if (at.pathname === '/connect/') {
      assert.equal((await ask(get('a'), get('b'))).kind, 'regulations', question);
    } else if (at.pathname === '/record/') {
      const item = (await record(get('id')))!;
      assert.ok(item, question);
      // An agency's question is about what became of it, and a regulation's about the law it cites.
      const answered = get('id').startsWith('agency/') ? item.x?.events?.length : item.e?.some(([group]) => group === 'authority');
      assert.ok(answered, question);
    } else if (at.pathname === '/rules/') {
      const [first] = await suggest(get('q'));
      assert.equal(first.label.toLowerCase(), get('q'), question);
      const topic = (await record(`${manifest.lists[first.list].slug}/${first.local}`))!;
      assert.equal(manifest.lists[first.list].slug, 'fr-topic', question);
      assert.ok(topic.e!.some(([group, , rows]) => group === 'regulations' && rows.length > 0), question);
    } else assert.fail(`${question} leads to a page that this test does not open`);
  }
});

test('an agency that ended wrote its regulations, and one of today writes them', { skip }, async () => {
  const gone = 'agency/international-development-cooperation-agency';
  const { tie } = await import('./src/words.ts');
  const words = async (from: string, to: string) => { const near = (await linkOf(from, to))!; return tie(near.link, near.ended); };
  assert.equal(await words(gone, 'cfr/22-1203'), 'wrote');
  assert.equal(await words('cfr/22-1203', gone), 'was written by');
  assert.equal(await words('agency/environmental-protection-agency', 'cfr/40-112'), 'writes');
  assert.equal(await words('cfr/40-112', 'agency/environmental-protection-agency'), 'is written by');
});
