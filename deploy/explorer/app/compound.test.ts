import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { createServer } from 'vite';
import { place } from './src/text.ts';
import type { Idea } from './src/ideas.ts';
import { MANIFEST_FILE } from './src/data.ts';
import { DATA_BASE } from './src/config.ts';

const EPA = 'agency/environmental-protection-agency';
const FAA = 'agency/federal-aviation-administration';
const OSHA = 'agency/occupational-safety-and-health-administration';
const DOT = 'agency/transportation-department';
const ED = 'agency/education-department';
const DOE = 'agency/energy-department';
const USDA = 'agency/agriculture-department';
const OPE = 'ecfr-agency/office-of-postsecondary-education';
const OIL = 'fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327';
const SAFETY = 'fr-topic/019fc4eb-9000-7f19-bf8e-ef6b17a1b9ef';
const LOANS = 'fr-topic/019fc4eb-9000-74e6-b0bc-02569cb6f38f';
const AID = 'fr-topic/019fc4eb-9000-7396-93ca-4c9595ee7c43';
const STUDENTS = 'fr-topic/019fc4eb-9000-7bac-b754-89b943ef47c0';
const AIRCRAFT = '019fc4eb-9000-7678-8a95-4342af382919';
const WIDE = 'fr-topic/019fc4eb-9000-78e6-b478-622fc5d4dd26';
const WATER = 'law/95-217';
const CANCELLATION = 'usc/20-1087j';

const things = [
  [EPA, 'Environmental Protection Agency', 'EPA'],
  [FAA, 'Federal Aviation Administration', 'FAA'],
  [OSHA, 'Occupational Safety and Health Administration'],
  [DOT, 'Transportation Department', 'DOT'],
  [USDA, 'Agriculture Department', 'USDA'],
  [OIL, 'Oil pollution'],
  [SAFETY, 'Occupational safety and health'],
  [LOANS, 'Loan programs-education'],
  [AID, 'Student aid'],
  [STUDENTS, 'Students'],
  [`fr-topic/${AIRCRAFT}`, 'Aircraft'],
  [WIDE, 'Penalties'],
  [WATER, 'Clean Water Act of 1977'],
  [CANCELLATION, '20 U.S.C. § 1087j: Loan cancellation for teachers'],
  ['usc/5-553', '5 U.S.C. § 553: Rule making'],
  [ED, 'Education Department', 'ED'],
  [DOE, 'Energy Department', 'DOE'],
  [OPE, 'Office of Postsecondary Education, Department of Education'],
  ['fr-topic/aviation-safety', 'Aviation safety'],
  ['agency/insular-affairs-office', 'Insular Affairs Office', 'ID'],
  ['agency/world-health-organization', 'World Health Organization', 'WHO'],
  ['agency/technology-office', 'Technology Office', 'TO'],
  ['agency/agency-for-international-development', 'Agency for International Development', 'AID'],
  ['agency/federal-housing-administration', 'Federal Housing Administration'],
  ['agency/nuclear-regulatory-commission', 'Nuclear Regulatory Commission', 'NRC'],
  ['ecfr-agency/nuclear-regulatory-commission', 'Nuclear Regulatory Commission'],
  ['agency/neighborhood-reinvestment-corporation', 'Neighborhood Reinvestment Corporation', 'NRC'],
  ['law/88-206', 'Clean Air Act of 1963'],
  ['law/91-604', 'Clean Air Act of 1970'],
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
    ['10-429', 'Energy conservation program', edges(DOE), []],
    ['24-200', 'Introduction to FHA programs', edges('agency/federal-housing-administration'), []],
    ['33-155', 'Oil or hazardous material pollution prevention regulations for vessels', edges(OIL), []],
    ['34-674', 'Federal Perkins Loan Program', edges(LOANS, ED, AID, STUDENTS), [at(CANCELLATION)]],
    ['34-685', 'William D. Ford Federal Direct Loan Program', edges(LOANS, OPE, AID, CANCELLATION), []],
    ['40-112', 'Oil pollution prevention', edges(EPA, OIL, WIDE), []],
    ['40-136', 'Guidelines establishing test procedures for the analysis of pollutants', edges(EPA, WATER), edges(FAA)],
    ['40-19', 'Decision making', edges(EPA, WIDE, 'usc/5-553'), []],
    ['7-246', 'Special supplemental nutrition program', edges(USDA), []],
    ['1-1', 'Real ID, drones and water access requirements', edges('agency/insular-affairs-office', 'agency/world-health-organization',
      'agency/technology-office', 'agency/agency-for-international-development', 'agency/neighborhood-reinvestment-corporation'), []],
  ],
  up: [[at(FAA), at(DOT)], [at(DOT), at(FAA)]],
  writers: [[at(OPE), at(ED)]],
  wide: edges(WIDE, 'usc/5-553'),
};

const ideas: Idea[] = [
  { k: 'lcsh/sh85039623', n: 'Drone aircraft', m: [],
    p: [['14-107', 'Small unmanned aircraft systems', '14 CFR Part 107', 'unmanned aircraft'],
      ['6-124', 'Counter-Unmanned Aircraft System Authority', '6 CFR Part 124', 'unmanned aircraft'],
      ['40-112', 'Outside the FAA', '', 'unmanned aircraft']] },
  { k: 'lcsh/sh85049596', n: 'Aircraft', m: [], t: [[AIRCRAFT, 'Aircraft', 90], ['019fc4eb-9000-78e6-b478-622fc5d4dd26', 'Penalties', 200]] },
  { k: 'lcsh/related', n: 'Aviation', m: [], o: [['aviation-safety', 'Aviation safety', 1]] },
  { k: 'lcsh/sh85129274', n: 'Student loans', m: [], t: [[LOANS.slice('fr-topic/'.length), 'Loan programs-education', 18]] },
  { k: 'lcsh/poison', n: 'Poisons', m: [], t: [[OIL.slice('fr-topic/'.length), 'Oil pollution', 1]] },
  { k: 'lcsh/bread', n: 'Bread', m: [], p: [['7-246', 'Special supplemental nutrition program', '', 'bread']] },
  { k: 'lcsh/redirect', n: 'Air traffic', m: [], t: [[AIRCRAFT, 'Aircraft', 90, 1]] },
];
const ideaKeys = [['=drone', 0], ['?drone', 1], ['=flying', 2], ['=student loan', 3], ['~gift', 4], ['~pain', 5], ['=air traffic', 6]] as const;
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
    if (input === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({
      format: 3, avgLength: 1, version: 'compound-fixture', lists: [], ties: 'ties-fixture', ideas: { at: 'ideas', perFile: 64, keyFiles: 1 },
    });
    if (input.endsWith('/ties-fixture.bin')) return new Response(gz(JSON.stringify(ties)));
    if (input.endsWith('/ideas/k/0.bin')) return new Response(gz(new Uint8Array(packedKeys.buffer)));
    if (input.endsWith('/ideas/0.bin')) return new Response(gz(JSON.stringify(ideas)));
    throw new Error(`Unexpected fetch: ${input}`);
  });
  await start();

  await t.test('named anchors and published subject links lead to named CFR authority', async () => {
    const [oil, drone, safety, water, loan] = await Promise.all([
      compoundSearch('epa oil pollution'),
      compoundSearch('faa rules for drones'),
      compoundSearch('occupational safety and health administration rules'),
      compoundSearch('clean water act of 1977 regulations'),
      compoundSearch('student loan cancellation'),
    ]);
    assert.deepEqual(oil?.anchors.map(({ key }) => key), [EPA, OIL]);
    assert.deepEqual(oil?.parts.map(({ local }) => local), ['40-112']);
    assert.equal(oil?.connectUrl, `/connect/?a=${EPA}&b=${OIL}`);
    assert.deepEqual(drone?.parts.map(({ local }) => local), ['14-107', '14-47']);
    assert.match(drone.parts[0].via ?? '', /unmanned aircraft/);
    assert.match(drone.parts[1].via ?? '', /Aircraft/);
    assert.deepEqual(safety?.anchors.map(({ key }) => key), [OSHA]);
    assert.deepEqual(safety?.parts.map(({ local }) => local), ['29-1910']);
    assert.deepEqual(water?.anchors.map(({ key }) => key), [WATER]);
    assert.deepEqual(water?.parts.map(({ local }) => local), ['40-136']);
    assert.deepEqual(loan?.anchors.map(({ key }) => key), [LOANS]);
    assert.equal(loan?.residual, 'cancellation');
    assert.deepEqual(loan?.parts.map(({ local }) => local), ['34-685']);
    assert.match(loan.parts[0].via ?? '', /Loan cancellation for teachers/);
    assert.match((await compoundSearch('epa clean water'))?.parts[0].via ?? '', /Cited authority “Clean Water Act of 1977”/);
  });

  await t.test('uses publisher codes, agency parents, and reviewed writer links', async () => {
    assert.match((await compoundSearch('dot drones'))?.parts[0].via ?? '', /Through Federal Aviation Administration/);
    const education = await compoundSearch('ed rules');
    assert.deepEqual(education?.anchors.map(({ key }) => key), [ED]);
    assert.deepEqual(education?.parts.map(({ local }) => local), ['34-674', '34-685']);
    assert.match(education.parts[1].via ?? '', /Through Office of Postsecondary Education/);
    assert.deepEqual((await compoundSearch('doe rules'))?.parts.map(({ local }) => local), ['10-429']);
    assert.equal(await compoundSearch('nrc regulations'), null);
    assert.deepEqual((await compoundSearch('nuclear regulatory commission regulations'))?.parts.map(({ local }) => local), ['10-20']);
    assert.equal(await compoundSearch('clean air act regulations'), null);
  });

  await t.test('matches titles and direct topics and refuses ungrounded or foreign meanings', async () => {
    assert.match((await compoundSearch('epa prevention'))?.parts[0].via ?? '', /regulation title/);
    assert.match((await compoundSearch('faa aviation'))?.parts[0].via ?? '', /Federal Register topic/);
    for (const query of ['faa flying', 'faa air traffic', 'epa gift', 'usda pain', 'student loan forgiveness', 'epa oil spill']) {
      assert.equal(await compoundSearch(query), null, query);
    }
  });

  await t.test('refuses boilerplate, ordinary words as agency codes, spans, and requests for laws or orders', async () => {
    for (const query of [
      'rules of the faa', 'epa and', 'epa rule making', 'who drones', 'real id rules', 'student aid rules',
      'access to water', 'aid requirements', 'fha rules', 'faa penalties', 'epa faa', 'faa guidelines', 'epa zzyxq', 'zzqq blah',
      'environmental protection agency', 'epa laws', 'epa orders',
    ]) {
      assert.equal(await compoundSearch(query), null, query);
    }
  });

  assert.equal(requests.filter((path) => path.endsWith('/ties-fixture.bin')).length, 1);
  assert.ok(requests.every((path) => path === `${DATA_BASE}${MANIFEST_FILE}` || /\/(?:ties-fixture\.bin|ideas\/)/.test(path)), requests.join('\n'));
});
