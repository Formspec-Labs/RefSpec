import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { createServer } from 'vite';
import { place } from './src/text.ts';
import type { Idea } from './src/ideas.ts';

const EPA = 'agency/environmental-protection-agency';
const FAA = 'agency/federal-aviation-administration';
const OSHA = 'agency/occupational-safety-and-health-administration';
const DOT = 'agency/transportation-department';
const OIL = 'fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327';
const SAFETY = 'fr-topic/019fc4eb-9000-7f19-bf8e-ef6b17a1b9ef';
const LOANS = 'fr-topic/019fc4eb-9000-74e6-b0bc-02569cb6f38f';
const AIRCRAFT = '019fc4eb-9000-7678-8a95-4342af382919';
const WIDE = 'fr-topic/019fc4eb-9000-78e6-b478-622fc5d4dd26';
const WATER = 'law/95-217';
const CANCELLATION = 'usc/20-1087j';

const things = [
  [EPA, 'Environmental Protection Agency'],
  [FAA, 'Federal Aviation Administration'],
  [OSHA, 'Occupational Safety and Health Administration'],
  [DOT, 'Transportation Department'],
  [OIL, 'Oil pollution'],
  [SAFETY, 'Occupational safety and health'],
  [LOANS, 'Loan programs-education'],
  [`fr-topic/${AIRCRAFT}`, 'Aircraft'],
  [WIDE, 'Penalties'],
  [WATER, 'Clean Water Act of 1977'],
  [CANCELLATION, '20 U.S.C. § 1087j: Loan cancellation for teachers'],
  ['usc/5-553', '5 U.S.C. § 553: Rule making'],
  ['agency/education-department', 'Education Department', 'ED'],
  ['ecfr-agency/example', 'Test office', 'NOTFED'],
  ['fr-topic/aviation-safety', 'Aviation safety'],
  ['agency/neighborhood-reinvestment-corporation', 'Neighborhood Reinvestment Corporation'],
  ['agency/nuclear-regulatory-commission', 'Nuclear Regulatory Commission'],
];
const at = (key: string) => things.findIndex(([k]) => k === key);
const edges = (...keys: string[]) => keys.map(at);
const ties = {
  things,
  parts: [
    ['14-107', 'Small unmanned aircraft systems', edges(FAA, `fr-topic/${AIRCRAFT}`, 'fr-topic/aviation-safety'), []],
    ['14-47', 'Aircraft registration', edges(FAA, `fr-topic/${AIRCRAFT}`), []],
    ['14-13', 'Investigative and enforcement procedures', edges(FAA, WIDE, 'usc/5-553'), []],
    ['29-1910', 'Occupational safety and health standards', edges(OSHA, SAFETY, 'usc/5-553'), []],
    ['10-20', 'Standards for protection against radiation', edges('agency/nuclear-regulatory-commission', SAFETY), []],
    ['24-4000', 'Organization and functions', edges('agency/neighborhood-reinvestment-corporation'), []],
    ['33-155', 'Oil or hazardous material pollution prevention regulations for vessels', edges(OIL), []],
    ['34-674', 'Federal Perkins Loan Program', edges(LOANS, 'agency/education-department'), [at(CANCELLATION)]],
    ['34-685', 'William D. Ford Federal Direct Loan Program', edges(LOANS, 'agency/education-department', CANCELLATION), []],
    ['40-112', 'Oil pollution prevention', edges(EPA, OIL, WIDE), []],
    ['40-136', 'Guidelines establishing test procedures for the analysis of pollutants', edges(EPA, WATER), []],
    ['40-19', 'Enforcement procedures', edges(EPA, WIDE, 'usc/5-553'), []],
  ],
  up: [[at(FAA), at(DOT)], [at(DOT), at(FAA)]],
  wide: edges(WIDE, 'usc/5-553'),
};

const ideas: Idea[] = [
  { k: 'lcsh/sh85039623', n: 'Drone aircraft', m: [],
    p: [['14-107', 'Small unmanned aircraft systems', '14 CFR Part 107', 'unmanned aircraft'],
      ['6-124', 'Counter-Unmanned Aircraft System Authority', '6 CFR Part 124', 'unmanned aircraft'],
      ['40-112', 'Outside the FAA', '', 'unmanned aircraft']] },
  { k: 'lcsh/sh85049596', n: 'Aircraft', m: [], t: [[AIRCRAFT, 'Aircraft', 90], ['019fc4eb-9000-78e6-b478-622fc5d4dd26', 'Penalties', 200]] },
  { k: 'lcsh/related', n: 'Aviation', m: [], o: [['aviation-safety', 'Aviation safety', 1]] },
];
const ideaKeys = [['=drone', 0], ['?drone', 1], ['=flying', 2]] as const;
const packedKeys = new Uint32Array(ideaKeys.map(([key, n]) => [...place(key), n]).sort((a, b) => a[0] - b[0]).flat());
const gz = (data: string | Uint8Array) => new Uint8Array(gzipSync(data));

test('compound search follows published links and Ideas without loading record key or title shards', async (t) => {
  const server = await createServer({
    root: fileURLToPath(new URL('./', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const { start } = await server.ssrLoadModule('/src/data.ts') as typeof import('./src/data.ts');
  const { compoundSearch } = await server.ssrLoadModule('/src/compound.ts') as typeof import('./src/compound.ts');
  const requests: string[] = [];
  t.mock.method(globalThis, 'fetch', async (input: string) => {
    requests.push(input);
    if (input === '/data/manifest-2.json') return Response.json({
      version: 'compound-fixture', lists: [], ties: 'ties-fixture', ideas: { at: 'ideas', perFile: 64, keyFiles: 1 },
    });
    if (input.endsWith('/ties-fixture.bin')) return new Response(gz(JSON.stringify(ties)));
    if (input.endsWith('/ideas/k/0.bin')) return new Response(gz(new Uint8Array(packedKeys.buffer)));
    if (input.endsWith('/ideas/0.bin')) return new Response(gz(JSON.stringify(ideas)));
    throw new Error(`Unexpected fetch: ${input}`);
  });
  await start();

  await t.test('the five civic questions land on their linked CFR parts', async () => {
    const [oil, drone, safety, water, loan] = await Promise.all([
      compoundSearch('epa oil spill'),
      compoundSearch('faa drones'),
      compoundSearch('osha workplace safety'),
      compoundSearch('clean water act regulations'),
      compoundSearch('student loan forgiveness'),
    ]);
    assert.deepEqual(oil?.anchors.map(({ key }) => key), [EPA, OIL]);
    assert.deepEqual(oil?.parts.map(({ local }) => local), ['40-112']);
    assert.equal(oil?.connectUrl, `/connect/?a=${EPA}&b=${OIL}`);
    assert.deepEqual(drone?.parts.map(({ local }) => local), ['14-107', '14-47']);
    assert.match(drone.parts[0].via ?? '', /unmanned aircraft/);
    assert.match(drone.parts[1].via ?? '', /Aircraft/);
    assert.deepEqual(safety?.anchors.map(({ key }) => key), [OSHA, SAFETY]);
    assert.deepEqual(safety?.parts.map(({ local }) => local), ['29-1910']);
    assert.deepEqual(water?.anchors.map(({ key }) => key), [WATER]);
    assert.deepEqual(water?.parts.map(({ local }) => local), ['40-136']);
    assert.equal(loan?.residual, 'forgiveness');
    assert.deepEqual(loan?.parts.map(({ local }) => local), ['34-685']);
    assert.match(loan.parts[0].via ?? '', /Loan cancellation for teachers/);
  });

  await t.test('uses office links, optional codes, titles, and direct and nearby topics', async () => {
    assert.match((await compoundSearch('dot drones'))?.parts[0].via ?? '', /Through Federal Aviation Administration/);
    assert.deepEqual((await compoundSearch('ed rules'))?.parts.map(({ local }) => local), ['34-674', '34-685']);
    assert.equal(await compoundSearch('notfed rules'), null);
    assert.match((await compoundSearch('epa prevention'))?.parts[0].via ?? '', /regulation title/);
    assert.match((await compoundSearch('faa aviation'))?.parts[0].via ?? '', /Federal Register topic/);
    assert.match((await compoundSearch('faa flying'))?.parts[0].via ?? '', /Related topic/);
    assert.deepEqual((await compoundSearch('nrc regulations'))?.parts.map(({ local }) => local), ['10-20']);
  });

  await t.test('wide things and unrelated records cannot serve as links', async () => {
    assert.equal(await compoundSearch('faa penalties'), null);
    assert.equal(await compoundSearch('epa faa'), null);
    assert.equal(await compoundSearch('epa rule making'), null);
    assert.equal(await compoundSearch('epa zzyxq'), null);
    assert.equal(await compoundSearch('zzqq blah'), null);
    assert.equal(await compoundSearch('environmental protection agency'), null);
  });

  assert.equal(requests.filter((path) => path.endsWith('/ties-fixture.bin')).length, 1);
  assert.ok(requests.every((path) => /\/(?:manifest-2\.json|ties-fixture\.bin|ideas\/)/.test(path)), requests.join('\n'));
});
