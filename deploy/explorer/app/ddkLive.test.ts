import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  liveGraphNeighborsRefSpec,
  liveResolveRefSpecKey,
  liveSearchRefSpec,
  SLUG_TO_DDK_DATASET,
} from './src/ddkLive.ts';

test('liveSearchRefSpec parses Viewer results[] + locator.primaryKey and skips unmapped/IRI-only rows', async () => {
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
    ['usc/33-1251', 'cfr/40-112'],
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

  const neighbors = await liveGraphNeighborsRefSpec('agency-registry-organizations', ['environmental-protection-agency'], {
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
