import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ddkNodeKey } from './src/connect.ts';
import { test } from 'node:test';
import {
  explorerKeyForDataset,
  liveGraphNeighborsRefSpec,
  liveResolveRefSpecKey,
  liveSearchRefSpec,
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
    ['usc/33-1251', 'cfr/40-112', 'agency/environmental-protection-agency'],
  );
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
  const tables = readFileSync(new URL('../data/tables.py', import.meta.url), 'utf8');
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
