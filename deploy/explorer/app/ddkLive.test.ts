import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ddkNodeKey } from './src/connect.ts';
import { test } from 'node:test';
import {
  ATLAS_CONCEPT_SLUG_TO_SCHEME,
  ddkTargetForSlug,
  explorerKeyForDataset,
  liveGraphNeighborsRefSpec,
  liveResolveRefSpecKey,
  liveSearchForList,
  liveSearchRefSpec,
  SCHEME_TO_ATLAS_SLUG,
  SLUG_TO_DDK_DATASET,
} from './src/ddkLive.ts';

test('liveSearchRefSpec parses Viewer results[] + locator.primaryKey and resolves agency IRIs and skips unmapped rows', async () => {
  const hits = await liveSearchRefSpec('water', {
    baseUrl: 'https://ddk.spicygov.ai',
    fetchImpl: (async (url, init) => {
      assert.equal(String(url), 'https://ddk.spicygov.ai/api/search');
      assert.equal(init?.method, 'POST');
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      assert.equal(body.catalogId, 'refspec');
      assert.equal(body.query, 'water');
      return Response.json({
        results: [
          {
            title: '33 U.S.C. 1251',
            snippet: { text: 'Congressional declaration of goals and policy.' },
            locator: {
              catalogId: 'refspec',
              dataset: 'usc-section-names',
              primaryKey: { title: '33', section: '1251' },
            },
          },
          {
            title: '40 CFR 112',
            locator: {
              catalogId: 'refspec',
              dataset: 'cfr-part-agencies',
              primaryKey: { cfr_title: '40', cfr_part: '112', ecfr_agency: 'epa' },
            },
          },
          {
            title: 'EPA (IRI only)',
            locator: {
              catalogId: 'refspec',
              dataset: 'agency-registry-organizations',
              primaryKey: { resource_iri: 'urn:ref:federal-register-agency:145' },
            },
          },
          {
            title: 'General Provisions',
            locator: {
              catalogId: 'refspec',
              catalogTitle: 'RefSpec',
              dataset: 'usc-titles',
              datasetId: 'urn:refspec:dataset:usc-titles',
              primaryKey: { title: 1 },
              versionId: 'urn:refspec:version:usc-titles',
            },
          },
          {
            title: 'Unmapped table',
            locator: {
              catalogId: 'refspec',
              dataset: 'usc-popular-names',
              primaryKey: { row: 1 },
            },
          },
        ],
      });
    }) as typeof fetch,
  });
  assert.deepEqual(
    hits?.map((h) => h.key),
    ['usc/33-1251', 'cfr/40-112', 'agency/environmental-protection-agency', 'usc-title/1'],
  );
  assert.equal(hits?.at(-1)?.label, 'General Provisions');
  assert.equal(SLUG_TO_DDK_DATASET.usc, 'usc-section-names');
  assert.equal(SLUG_TO_DDK_DATASET.cfr, 'cfr-parts');
  assert.equal(SLUG_TO_DDK_DATASET.law, 'laws');
});

test('liveResolveRefSpecKey requires indexName/fields, normalizes scalar keys, and neighbors map catalog datasets', async () => {
  assert.equal(await liveResolveRefSpecKey('agency-projection', 'EPA'), null);

  const resolved = await liveResolveRefSpecKey('agency-projection', 'EPA', {
    fields: ['source_value'],
    keyEncoding: 'raw',
    fetchImpl: (async (url, init) => {
      assert.equal(String(url), 'https://ddk.spicygov.ai/api/resolve');
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      assert.equal(body.catalogId, 'refspec');
      assert.equal(body.key, 'EPA');
      return Response.json({
        matches: [{
          dataset: 'agency-projection',
          matchedKey: 'EPA',
          successorKey: 'environmental-protection-agency',
          keyKind: 'alias',
          payload: { slug: 'environmental-protection-agency' },
        }],
      });
    }) as typeof fetch,
  });
  assert.deepEqual(resolved?.[0]?.matchedKey, ['EPA']);
  assert.deepEqual(resolved?.[0]?.successorKey, ['environmental-protection-agency']);

  const neighbors = await liveGraphNeighborsRefSpec('agency-registry-organizations', ['urn:ref:federal-register-agency:145'], {
    direction: 'out',
    fetchImpl: (async (url, init) => {
      assert.equal(String(url), 'https://ddk.spicygov.ai/api/graph');
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      assert.equal(body.action, 'neighbors');
      return Response.json({
        neighbors: [
          {
            edgeId: 'urn:refspec:rel:agency-cfr',
            direction: 'out',
            target: { dataset: 'cfr-part-agencies', key: ['40', '112', 'epa'], label: '40 CFR Part 112', external: false },
          },
        ],
      });
    }) as typeof fetch,
  });
  assert.equal(neighbors?.[0]?.key, 'cfr/40-112');
  assert.equal(neighbors?.[0]?.name, '40 CFR Part 112');
});

test('live DDK helpers enforce host allowlist, abort signal, byte cap, and instant null fallback', async () => {
  for (const fetchImpl of [
    (async () => {
      throw new TypeError('offline');
    }) as typeof fetch,
    (async () => new Response('down', { status: 503 })) as typeof fetch,
    (async () => new Response('', { status: 302, headers: { location: 'https://evil.example/' } })) as typeof fetch,
    (async () => new Response('not-json', { status: 200 })) as typeof fetch,
  ]) {
    assert.equal(await liveSearchRefSpec('water', { fetchImpl }), null);
    assert.equal(await liveResolveRefSpecKey('agency-projection', 'EPA', { fields: ['source_value'], fetchImpl }), null);
    assert.equal(await liveGraphNeighborsRefSpec('agency-registry-organizations', ['epa'], { fetchImpl }), null);
  }
  assert.equal(await liveSearchRefSpec('water', { baseUrl: 'https://evil.example' }), null);
  const controller = new AbortController();
  controller.abort();
  assert.equal(await liveSearchRefSpec('water', { signal: controller.signal }), null);
});

test('graph keys round-trip the primary columns and types in tables.py and the agency registry', async () => {
  const tables = readFileSync(new URL('../../../src/refspec/civic/tables.py', import.meta.url), 'utf8');
  const catalog = readFileSync(new URL('../../ddk/catalog.py', import.meta.url), 'utf8');
  assert.match(tables, /def number\([^]*?pa\.int32\(\)/);
  assert.match(catalog, /ORG: Table\([^]*?keys="resource_iri"/);
  const cases = [
    ['law', '111-148', { law: '111-148' }],
    ['usc', '42-1395w-4', { title: 42, section: '1395w-4' }],
    ['cfr', '41-201-1', { cfr_title: 41, cfr_part: '201-1' }],
    ['agency', 'environmental-protection-agency', { resource_iri: 'urn:ref:federal-register-agency:145' }],
    ['eo', '12866', { executive_order: '12866' }],
    ['omb-form', '0579-0146', { control_number: '0579-0146' }],
  ] as const;
  for (const [slug, local, primary] of cases) {
    const dataset = SLUG_TO_DDK_DATASET[slug];
    if (slug !== 'agency') {
      const schema = tables.split(`"${dataset}": [`)[1]?.split(']')[0];
      const columns = [...schema.matchAll(/(number|needed)\("([^"]+)"/g)].slice(0, Object.keys(primary).length);
      assert.deepEqual(columns.map(([, kind, name]) => [name, kind === 'number' ? 'number' : 'string']),
        Object.entries(primary).map(([name, value]) => [name, typeof value]), dataset);
    }
    const key = ddkNodeKey(slug, local);
    assert.deepEqual(key, Object.values(primary));
    const neighbors = await liveGraphNeighborsRefSpec(dataset, key!, {
      fetchImpl: async (_, init) => {
        assert.deepEqual(JSON.parse(String(init?.body)).node, { dataset, key: Object.values(primary) });
        return Response.json({ neighbors: [] });
      },
    });
    assert.deepEqual(neighbors, []);
    const expected = { key: `${slug}/${local}`, listSlug: slug };
    assert.deepEqual(explorerKeyForDataset(dataset, {}, primary), expected);
    assert.deepEqual(explorerKeyForDataset(dataset, { key }, null), expected);
  }
  assert.equal(ddkNodeKey('usc', 'bad-123'), null);
  assert.equal(ddkNodeKey('agency', 'no-such-office'), null);
  assert.equal(explorerKeyForDataset(SLUG_TO_DDK_DATASET.agency, { key: ['urn:ref:federal-register-agency:999999'] }, null), null);
});

test('the OMB filter requests the control-number dataset and returns record URLs under omb-form', async () => {
  const hits = await liveSearchRefSpec('tuberculosis', {
    dataset: SLUG_TO_DDK_DATASET['omb-form'],
    fetchImpl: async (_, init) => {
      const { dataset } = JSON.parse(String(init?.body));
      assert.equal(dataset, 'omb-control-numbers');
      return Response.json({ rows: [{ dataset, key: ['0579-0146'], title: 'Tuberculosis' }] });
    },
  });
  assert.equal(hits?.[0].key, 'omb-form/0579-0146');
  assert.equal(hits?.[0].listSlug, 'omb-form');
});

test('civic scheme routing uses the 27 schemes from the Explorer list index', () => {
  const slugs = new Set(('sam-org opm-agency court bill-status cfr-title unified-agenda agenda-authority cra-form ' +
    'fr-thesaurus fr-topic crs-subject policy-area gao-topic award-type assistance spending-field spending-code ' +
    'budget-code treasury-account fund-group lobby-issue lobby-filing nature-of-suit oversight-report govinfo ferc ferc-docket').split(' '));
  const prefix = 'urn:ref:atlas-resource-scheme:';
  const lists = readFileSync(new URL('../data/lists.tsv', import.meta.url), 'utf8');
  const expected = Object.fromEntries(lists.trim().split('\n').slice(1).map((line) => line.split('\t'))
    .filter(([, slug]) => slugs.has(slug)).map(([scheme, slug]) => [slug, prefix + scheme]));
  assert.equal(SCHEME_TO_ATLAS_SLUG.size, 27);
  assert.deepEqual(ATLAS_CONCEPT_SLUG_TO_SCHEME, expected);
  for (const [slug, scheme] of Object.entries(expected)) {
    assert.deepEqual(ddkTargetForSlug(slug), slug === 'court' ? { dataset: 'courtlistener-courts' } : { dataset: 'atlas-concepts', scheme });
    assert.equal(SCHEME_TO_ATLAS_SLUG.get(scheme), slug);
  }
  assert.equal(ddkTargetForSlug('eurovoc'), null);
  assert.equal(ddkTargetForSlug('constructor'), null);
});

test('dedicated civic tables round-trip typed keys and Explorer addresses', () => {
  const cases = [
    ['ecfr-agency', 'environmental-protection-agency', 'ecfr-agencies', { ecfr_agency: 'environmental-protection-agency' }],
    ['county', '09001', 'county-succession', { county_fips: '09001' }],
    ['id', 'county-fips-2022', 'identifier-definitions', { name: 'county-fips-2022' }],
    ['naics', '31-33', 'naics', { code: '31-33' }],
    ['psc', '7g20', 'psc', { code: '7G20' }],
    ['fec', 'fec-committee-designation.a', 'fec-codes', { kind: 'committeeDesignation', code: 'A' }],
    ['fec', 'fec-party.d-c', 'fec-codes', { kind: 'party', code: 'D/C' }],
    ['usc-title', '54', 'usc-titles', { title: 54 }],
  ] as const;
  for (const [slug, local, dataset, primary] of cases) {
    const key = Object.values(primary);
    const expected = { key: `${slug}/${local}`, listSlug: slug };
    assert.deepEqual(ddkTargetForSlug(slug), { dataset });
    assert.deepEqual(ddkNodeKey(slug, local), key);
    assert.deepEqual(explorerKeyForDataset(dataset, {}, primary), expected);
    assert.deepEqual(explorerKeyForDataset(dataset, { key }, null), expected);
  }
  assert.equal(explorerKeyForDataset('fec-codes', { key: ['unknown', 'A'] }, null), null);
  assert.equal(explorerKeyForDataset('usc-titles', { key: [53] }, null), null);
});

test('worker search keeps the U.S. Code title number and display label separate', async () => {
  const hits = await liveSearchRefSpec('public health', {
    dataset: 'usc-titles',
    fetchImpl: async () => Response.json({ rows: [
      { dataset: 'usc-titles', key: [42], title: 'The Public Health and Welfare' },
      { dataset: 'usc-titles', key: [53], title: '42' },
      { dataset: 'naics', key: ['62'], title: 'Health Care and Social Assistance' },
    ] }),
  });
  assert.deepEqual(hits?.map(({ key, label }) => [key, label]), [
    ['usc-title/42', 'The Public Health and Welfare'],
  ]);
});

test('graph lookup refuses missing codes, inverted ranges, and whitespace in spending IDs', () => {
  assert.equal(ddkNodeKey('fec', 'fec-party'), null);
  assert.equal(ddkNodeKey('naics', '33-31'), null);
  assert.equal(ddkNodeKey('naics', '31-31'), null);
  for (const slug of ['spending-field', 'spending-code']) {
    for (const local of ['one two', 'one\ttwo', 'one\u0000two', 'one\u00a0two']) {
      assert.equal(ddkNodeKey(slug, local), null);
    }
  }
});

test('Atlas keys use native identifiers or the same notation rules as the static reader', () => {
  const cases = [
    ['sam-org', '100000000', 'urn:ref:federal-hierarchy-org:100000000', {}],
    ['opm-agency', 'AA00', 'urn:ref:opm-ehri-agency-subelement:AA00', {}],
    ['treasury-account', '000_0100', 'urn:ref:treasury-account:000%200100', {}],
    ['fund-group', 'Deposit_Fund', 'urn:ref:treasury-fast-book:fund-group:Deposit%20Fund', {}],
    ['spending-code', '1862LandGrantCollege.F', 'urn:ref:gsdm:domain-value:1862LandGrantCollege:default:F', {}],
    ['court', 'nmd', 'urn:ref:source-concept:v2:courtlistener:019fc4eb-9000-7002-b210-4fc16386726a',
      { notations_json: '["D.N.M.","nmd"]' }],
    ['unified-agenda', '019fc90d-39b8-72eb-af6e-48d8d84678f6',
      'urn:ref:source-concept:v2:unified-agenda-agency-relation:019fc90d-39b8-72eb-af6e-48d8d84678f6',
      { notations_json: '["Joint"]' }],
    ['bill-status', 'billstatus-action-codes.h14000',
      'urn:ref:source-concept:v2:billstatus-action-codes:019fc919-efa0-7036-a46e-b3d107589848',
      { notations_json: '["H14000"]', source_release: `urn:ref:atlas-release:v3:billstatus-action-codes:${'0'.repeat(64)}` }],
  ] as const;
  for (const [slug, local, resource, row] of cases) {
    const scheme = ATLAS_CONCEPT_SLUG_TO_SCHEME[slug];
    const expected = { key: `${slug}/${local}`, listSlug: slug };
    assert.deepEqual(explorerKeyForDataset('atlas-concepts', { scheme, ...row }, { resource }), expected);
    assert.deepEqual(ddkNodeKey(slug, local, resource), 'notations_json' in row && slug !== 'unified-agenda' ? null : [resource]);
  }
  assert.deepEqual(ddkNodeKey('treasury-account', '000_0100'), ['urn:ref:treasury-account:000%200100']);
  assert.deepEqual(ddkNodeKey('court', 'nmd'), ['nmd']);
});

test('Census roster keys keep their field names and leading zeros', () => {
  for (const [slug, dataset, field, fips, leadingZero] of [
    ['us-county', 'us-counties', 'county_fips', '51059', '01001'],
    ['us-state', 'us-states', 'state_fips', '51', '01'],
  ]) {
    assert.deepEqual(ddkTargetForSlug(slug), { dataset });
    for (const code of [fips, leadingZero]) {
      assert.deepEqual(ddkNodeKey(slug, code), [code]);
      const expected = { key: `${slug}/${code}`, listSlug: slug };
      assert.deepEqual(explorerKeyForDataset(dataset, {}, { [field]: code }), expected);
      assert.deepEqual(explorerKeyForDataset(dataset, { key: [code] }, null), expected);
    }
    assert.equal(ddkNodeKey(slug, '1'), null);
  }
});

test('both court datasets preserve Explorer addresses for mixed-case IDs and Florida circuit ordinals', () => {
  const scheme = ATLAS_CONCEPT_SLUG_TO_SCHEME.court;
  for (const [code, local, id, notations_json] of [
    ['txctapp13A', 'txctapp13a', '019fc4eb-9000-702d-ac85-02161d060874', ['txctapp13A']],
    ['txctapp13B', 'txctapp13b', '019fc4eb-9000-7e59-b6ab-5b0bc209a398', ['txctapp13B']],
    ['flacirct1', '1st', '019fc4eb-9000-79ba-b4d8-0032cbadcecf', ['1st', 'flacirct1']],
    ['flacirct20', '20th', '019fc4eb-9000-760d-92a6-19f517f36ae9', ['20th', 'flacirct20']],
  ] as const) {
    const resource = `urn:ref:source-concept:v2:courtlistener:${id}`;
    const expected = { key: `court/${local}`, listSlug: 'court' };
    assert.deepEqual(explorerKeyForDataset('courtlistener-courts', {}, { court_id: code }), expected);
    assert.deepEqual(explorerKeyForDataset('courtlistener-courts', { key: [code] }, null), expected);
    assert.deepEqual(explorerKeyForDataset('atlas-concepts', { scheme, notations_json }, { resource }), expected);
    assert.deepEqual(ddkNodeKey('court', local), [code]);
  }
  for (const code of ['', 'txctapp13/A', 'a'.repeat(33)]) {
    assert.equal(explorerKeyForDataset('courtlistener-courts', { court_id: code }, null), null);
  }
});

test('scoped court lookup tries the dedicated table before a scheme-checked Atlas fallback', async () => {
  const requests: string[] = [];
  const scheme = ATLAS_CONCEPT_SLUG_TO_SCHEME.court;
  const hits = await liveSearchForList('Texas', 'court', {
    fetchImpl: async (_, init) => {
      const { dataset, filters } = JSON.parse(String(init?.body));
      requests.push(dataset);
      if (dataset === 'courtlistener-courts') return new Response(null, { status: 404 });
      assert.deepEqual(filters, { scheme: [scheme] });
      return Response.json({ rows: [
        { dataset, scheme, key: ['urn:ref:source-concept:v2:courtlistener:019fc4eb-9000-7002-b210-4fc16386726a'],
          notations_json: ['txctapp13B'], title: 'Texas Court of Appeals' },
        { dataset, scheme: ATLAS_CONCEPT_SLUG_TO_SCHEME['policy-area'],
          key: ['urn:ref:source-concept:v2:loc-cgpa:019fc9f2-c758-73a7-81e8-e1ae4dfc7689'], title: 'Wrong scheme' },
      ] });
    },
  });
  assert.deepEqual(requests, ['courtlistener-courts', 'atlas-concepts']);
  assert.deepEqual(hits?.map(({ key }) => key), ['court/txctapp13b']);
});

const POLICY_RESOURCE = 'urn:ref:source-concept:v2:loc-cgpa:019fc9f2-c758-73a7-81e8-e1ae4dfc7689';
const POLICY_SCHEME = ATLAS_CONCEPT_SLUG_TO_SCHEME['policy-area'];
const GAO_SCHEME = ATLAS_CONCEPT_SLUG_TO_SCHEME['gao-topic'];

test('Atlas refuses unknown schemes, conflicting scheme evidence and indeterminate keys', () => {
  const newMexico = 'urn:ref:source-concept:v2:courtlistener:019fc4eb-9000-7002-b210-4fc16386726a';
  for (const row of [{}, { scheme: 'unknown' }, { scheme: GAO_SCHEME }]) {
    assert.equal(explorerKeyForDataset('atlas-concepts', row, { resource: POLICY_RESOURCE }), null);
  }
  assert.equal(explorerKeyForDataset('atlas-concepts', { scheme: GAO_SCHEME },
    { resource: POLICY_RESOURCE, scheme: POLICY_SCHEME }), null);
  assert.equal(explorerKeyForDataset('atlas-concepts', { scheme: POLICY_SCHEME }, { resource: 'garbage' }), null);
  assert.equal(explorerKeyForDataset('atlas-concepts', { scheme: ATLAS_CONCEPT_SLUG_TO_SCHEME.court },
    { resource: newMexico }), null);
  assert.equal(explorerKeyForDataset('atlas-concepts', {
    scheme: ATLAS_CONCEPT_SLUG_TO_SCHEME['bill-status'], notations_json: '["00","HOUSE"]',
    source_release: `urn:ref:atlas-release:v3:billstatus-summary-version-codes:${'0'.repeat(64)}`,
  }, { resource: 'urn:ref:source-concept:v2:billstatus-summary-version-codes:019fc919-efa0-7499-b9b1-56246ac67665' }), null);
  assert.equal(explorerKeyForDataset('atlas-concepts', {
    scheme: ATLAS_CONCEPT_SLUG_TO_SCHEME['bill-status'], notations_json: '["H14000"]',
    source_release: `urn:ref:atlas-release:v3:billstatus-summary-version-codes:${'0'.repeat(64)}`,
  }, { resource: 'urn:ref:source-concept:v2:billstatus-action-codes:019fc919-efa0-7036-a46e-b3d107589848' }), null);
  assert.equal(ddkNodeKey('court', 'nmd', POLICY_RESOURCE), null);
  assert.equal(ddkNodeKey('court', 'nysd', newMexico), null);
  assert.equal(ddkNodeKey('policy-area', '019fc4eb-9000-7002-b210-4fc16386726a', POLICY_RESOURCE), null);
  assert.equal(ddkNodeKey('sam-org', '100000136', 'urn:ref:federal-hierarchy-org:100000000'), null);
});

test('a policy-area search drops out-of-scheme hits even when the server ignores the filter', async () => {
  const target = ddkTargetForSlug('policy-area')!;
  const hits = await liveSearchRefSpec('agriculture', {
    ...target,
    fetchImpl: async (url, init) => {
      assert.equal(String(url), 'https://ddk.spicygov.ai/api/search');
      const body = JSON.parse(String(init?.body));
      assert.equal(body.dataset, 'atlas-concepts');
      assert.deepEqual(body.filters, { scheme: [POLICY_SCHEME] });
      assert.equal('scheme' in body, false);
      return Response.json({
        results: [
          { title: 'GAO Agriculture and Food', facets: { scheme: GAO_SCHEME }, locator: {
            dataset: body.dataset, primaryKey: { resource: 'urn:ref:gao-topic:agriculture-and-food' },
          } },
          { title: 'No scheme', dataset: body.dataset, key: [POLICY_RESOURCE] },
          { title: 'Wrong identifier', scheme: POLICY_SCHEME, dataset: body.dataset,
            key: ['urn:ref:gao-topic:agriculture-and-food'] },
          { title: 'Agriculture and Food', facets: { scheme: POLICY_SCHEME }, locator: {
            dataset: body.dataset, primaryKey: { resource: POLICY_RESOURCE },
          } },
        ],
      });
    },
  });
  assert.deepEqual(hits?.map(({ key, listSlug }) => [key, listSlug]),
    [['policy-area/019fc9f2-c758-73a7-81e8-e1ae4dfc7689', 'policy-area']]);
});

test('a coded Atlas search requires notation metadata, handles source_record-only Viewer payloads, and respects dataset', async () => {
  const scheme = ATLAS_CONCEPT_SLUG_TO_SCHEME['bill-status'];
  const resource = 'urn:ref:source-concept:v2:billstatus-action-codes:019fc919-efa0-7036-a46e-b3d107589848';

  // Older Viewer indexes exposing only metadata.source_record fail closed rather than emitting broken keys.
  const currentViewerRow = {
    title: 'Introduced in House',
    facets: { scheme, source_release: `urn:ref:atlas-release:v3:billstatus-action-codes:${'0'.repeat(64)}` },
    metadata: { source_record: 'urn:ref:atlas-source-record:8064dea811eee3c0631c5fcc620bd5ad8856e6e119938c83465e78aee4f8185b' },
    locator: { catalogId: 'refspec', dataset: 'atlas-concepts', primaryKey: { resource } },
  };
  assert.deepEqual(
    await liveSearchRefSpec('introduced', {
      dataset: 'atlas-concepts', scheme,
      fetchImpl: async () => Response.json({ results: [currentViewerRow], page: 1, limit: 20, hasMore: false }),
    }),
    [],
  );

  // Once Viewer exposes metadata.notations_json, coded schemes resolve cleanly while still enforcing dataset & release parity.
  const enrichedRow = { ...currentViewerRow, metadata: { ...currentViewerRow.metadata, notations_json: '["H14000"]' } };
  const fetchImpl = async () => Response.json({ results: [enrichedRow], page: 1, limit: 20, hasMore: false });
  const hits = await liveSearchRefSpec('introduced', { dataset: 'atlas-concepts', scheme, fetchImpl });
  assert.deepEqual(hits?.map(({ key }) => key), ['bill-status/billstatus-action-codes.h14000']);
  assert.deepEqual(await liveSearchRefSpec('introduced', { dataset: 'usc-titles', scheme, fetchImpl }), []);
});
