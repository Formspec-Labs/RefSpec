import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  liveGraphNeighborsRefSpec,
  liveResolveRefSpecKey,
  liveSearchRefSpec,
} from './src/ddkLive.ts';

test('liveSearchRefSpec posts to /api/search for refspec and normalizes hits', async () => {
  const hits = await liveSearchRefSpec('epa', {
    baseUrl: 'https://ddk.spicygov.ai',
    fetchImpl: (async (url, init) => {
      assert.equal(String(url), 'https://ddk.spicygov.ai/api/search');
      assert.equal(init?.method, 'POST');
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      assert.equal(body.catalogId, 'refspec');
      assert.equal(body.query, 'epa');
      return Response.json({
        schema_version: 'ddk-search-graph-v2',
        rows: [
          {
            dataset: 'agency-registry-organizations',
            key: ['environmental-protection-agency'],
            title: 'Environmental Protection Agency',
            snippet: { text: 'Federal agency regulating pollution.' },
          },
        ],
      });
    }) as typeof fetch,
  });
  assert.equal(hits?.length, 1);
  assert.equal(hits?.[0]?.key, 'agency/environmental-protection-agency');
  assert.equal(hits?.[0]?.source, 'ddk-search-graph-v2');
});

test('liveResolveRefSpecKey and liveGraphNeighborsRefSpec return normalized payloads', async () => {
  const resolved = await liveResolveRefSpecKey('agency-projection', 'EPA', {
    fields: ['source_value'],
    keyEncoding: 'raw',
    fetchImpl: (async (url, init) => {
      assert.equal(String(url), 'https://ddk.spicygov.ai/api/resolve');
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      assert.equal(body.catalogId, 'refspec');
      assert.equal(body.key, 'EPA');
      return Response.json({
        matches: [{ dataset: 'agency-projection', matchedKey: ['EPA'], keyKind: 'alias', payload: { slug: 'environmental-protection-agency' } }],
      });
    }) as typeof fetch,
  });
  assert.equal(resolved?.[0]?.payload.slug, 'environmental-protection-agency');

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
            target: { dataset: 'cfr-part-agencies', key: ['40-112'], label: '40 CFR Part 112', external: false },
          },
        ],
      });
    }) as typeof fetch,
  });
  assert.equal(neighbors?.[0]?.key, 'cfr/40-112');
  assert.equal(neighbors?.[0]?.name, '40 CFR Part 112');
});

test('live DDK helpers return null on offline, HTTP 503, redirect, or invalid JSON for instant static fallback', async () => {
  for (const fetchImpl of [
    (async () => {
      throw new TypeError('offline');
    }) as typeof fetch,
    (async () => new Response('down', { status: 503 })) as typeof fetch,
    (async () => new Response('', { status: 302, headers: { location: 'https://evil.example/' } })) as typeof fetch,
    (async () => new Response('not-json', { status: 200 })) as typeof fetch,
  ]) {
    assert.equal(await liveSearchRefSpec('water', { fetchImpl }), null);
    assert.equal(await liveResolveRefSpecKey('agency-projection', 'EPA', { fetchImpl }), null);
    assert.equal(await liveGraphNeighborsRefSpec('agency-registry-organizations', ['epa'], { fetchImpl }), null);
  }
  assert.equal(await liveSearchRefSpec('water', { baseUrl: 'http://evil.example' }), null);
});
