import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build, createServer } from 'vite';
import type { Near, Ties } from './src/connect.ts';
import { CITING, said } from './src/words.ts';

// Freeze both the dated source and the complete first-page lookup made by c7db82ca5.
// Regenerate the two-column extract if GovInfo's table changes.
test('the offline lookup preserves all GovInfo starting pages, including shared pages', async () => {
  const source = new URL('../../../research/evidence/public-laws-2026-12-27/laws.tsv.xz', import.meta.url);
  const digest = (bytes: Buffer | string) => createHash('sha256').update(bytes).digest('hex');
  assert.equal(digest(readFileSync(source)), '7a8d09eb8b879a150481df36050ecc2a43433b64d9e98a86bbe183df9bf25129');
  const { default: pages } = await import('./statutes.ts');
  assert.deepEqual(pages['82-184'], ['law/90-347', 'law/90-348']);
  assert.equal(digest(JSON.stringify(pages)), '7518ff214760e32f44dc20ef01d867bc106e1e20295c46404b6d7ddec7179461');
});

test('Vite bundles both lookups from the repository root without external programs', async (t) => {
  const cwd = process.cwd();
  const path = process.env.PATH;
  t.after(() => {
    process.chdir(cwd);
    if (path === undefined) delete process.env.PATH;
    else process.env.PATH = path;
  });
  process.chdir(fileURLToPath(new URL('../../../', import.meta.url)));
  process.env.PATH = '';
  const result = await build({
    configFile: fileURLToPath(new URL('./vite.config.ts', import.meta.url)),
    build: { write: false }, logLevel: 'silent',
  });
  const chunks = [result].flat().flatMap((output) => 'output' in output ? output.output : [])
    .flatMap((entry) => entry.type === 'chunk' ? [entry.code] : []);
  assert.ok(chunks.some((js) => js.includes('denali-commission')));
  assert.ok(chunks.some((js) => js.includes('law/111-148') && js.includes('124-119')));
});

async function uiServer(t: TestContext) {
  const server = await createServer({
    root: fileURLToPath(new URL('./', import.meta.url)),
    server: { middlewareMode: true, ws: false, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  return server;
}

test('Path URLs preserve either picker and round-trip both keys without confusing query characters', async (t) => {
  const server = await uiServer(t);
  const { url } = await server.ssrLoadModule('/src/ui.tsx') as typeof import('./src/ui.tsx');
  const a = 'lcsh/sh85018593', b = 'lcsh/sh85024603';
  assert.equal(url.path(), '/path/');
  assert.equal(url.path(a), '/path/?from=' + a);
  assert.equal(url.path(undefined, b), '/path/?to=' + b);
  assert.equal(url.path(a, b), '/path/?from=' + a + '&to=' + b);
  const key = 'fr-topic/a & b+#';
  const parsed = new URL(url.path(a, key), 'https://example.org');
  assert.deepEqual(Object.fromEntries(parsed.searchParams), { from: a, to: key });
});

test('LinkMap handles citations to Code titles and lists without a citation note', async (t) => {
  const server = await uiServer(t);
  const { columns } = await server.ssrLoadModule('/src/map.tsx') as typeof import('./src/map.tsx');
  const ties: Ties = { partCount: 0, near: new Map(), spans: new Map(), names: new Map(), inside: new Map(), wide: new Set() };
  // 14 CFR 200 cites “49 U.S.C. Chapters 401, 411, 413, 415, 417, 461.”
  const edge: Near = { key: 'cfr/14-200', name: 'Definitions and Instructions', link: 'citedby',
    sources: [['rule', 'The note cites a chapter of this title.', '2026-12-11']] };
  const group = (from: string, link: Near) => columns([from], new Map([[from, [link]]]), ties, {})[0].groups[0];
  const title = group('usc-title/49', edge);
  assert.deepEqual(title.shown, [edge]);
  assert.match(title.by, /chapter.*appendix/i);
  assert.equal(title.by, `${CITING['usc-title']} ${said(edge.sources[0])}`);
  const forward: Near = { ...edge, key: 'usc-title/49', name: 'Transportation', link: 'cites' };
  assert.match(group('cfr/14-200', forward).by, /CFR parts.*U\.S\. Code/i);
  assert.equal(group('future/1', edge).by, said(edge.sources[0]));
  assert.equal(group('future/2', { ...forward, sources: [] }).by, '');
});
