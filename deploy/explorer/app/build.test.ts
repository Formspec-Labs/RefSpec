import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import { runInNewContext } from 'node:vm';
import { build, createLogger, createServer } from 'vite';
import { DATA_BASE, isExternalDataBase, resolveDataBase } from './src/config.ts';
import type { Near, Ties } from './src/connect.ts';
import { MANIFEST_FILE } from './src/data.ts';
import { CITING, said } from './src/words.ts';

const external = 'https://data.spicygov.ai/refspec-explorer/';
const configFile = fileURLToPath(new URL('./vite.config.ts', import.meta.url));

test('the data base defaults safely in Node and keeps one separator after a configured URL', () => {
  assert.equal(DATA_BASE, '/data/');
  assert.equal(resolveDataBase(), '/data/');
  assert.equal(resolveDataBase(''), '/data/');
  assert.equal(resolveDataBase('  '), '/data/');
  assert.equal(resolveDataBase('/'), '/');
  assert.equal(resolveDataBase(' /local '), '/local/');
  assert.equal(resolveDataBase('HTTP://localhost:3030'), 'http://localhost:3030/');
  assert.equal(resolveDataBase('  https://data.spicygov.ai/refspec-explorer  '), external);
  assert.equal(resolveDataBase(external), external);
  assert.ok(isExternalDataBase(external));
  assert.ok(isExternalDataBase('HTTP://localhost:3030/'));
  assert.ok(!isExternalDataBase('/data/'));
});

test('unsafe data bases fail before Vite can classify them as embedded or external', () => {
  for (const base of [
    'data', './data', '../data', '//host/path', ' ///host ', '/a//b', '/\\host', '/x?y', '/x#y', '/a/../b', '/..',
    '/%2e%2E/data', 'javascript:alert(1)', 'data:text/plain,x', 'file:///tmp/data/', 'ftp://host/',
    'http:host', 'https:/host', 'https://', 'https:///path', 'http://bad host', 'https://host:bad',
    'https://@host', 'https://user@host', 'https://:pass@host', 'https://user:pass@host', 'https://host?x=1',
    'https://host?', 'https://host#', 'https://host/#frag', 'https://host/a/../b', 'https://host/..',
    'https://host/a/.%2e/b', 'https://host/..\\b', 'https://host/.\t./b',
  ]) {
    assert.throws(() => resolveDataBase(base), /VITE_DATA_BASE/, base);
    assert.throws(() => isExternalDataBase(base), /VITE_DATA_BASE/, base);
  }
});

test('Vite embeds numbered manifests locally and leaves all data out of the external build', async (t) => {
  const root = mkdtempSync(join(tmpdir(), 'explorer-build-'));
  const data = join(root, 'input');
  const outDir = join(root, 'dist');
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const key of ['EXPLORER_DATA', 'VITE_DATA_BASE']) {
    const before = process.env[key];
    t.after(() => {
      if (before === undefined) delete process.env[key];
      else process.env[key] = before;
    });
  }
  mkdirSync(join(data, 'v3'), { recursive: true });
  writeFileSync(join(data, 'v3/lists.bin'), 'local shard');
  process.env.EXPLORER_DATA = data;
  delete process.env.VITE_DATA_BASE;
  const logger = createLogger('silent');
  const bundle = () => build({
    configFile, envDir: root, build: { outDir, emptyOutDir: true }, logLevel: 'warn', customLogger: logger,
  });
  const differences = [];
  for (const name of ['manifest.json', 'manifest-.json', 'manifest-x.json', 'manifest-03.json',
    'manifest-0.json', 'manifest-10.json', 'manifest-2.json', MANIFEST_FILE]) {
    const path = join(data, name);
    writeFileSync(path, JSON.stringify({ version: 'v3', format: Number(name.match(/\d+/)?.[0]), avgLength: 1 }));
    const copiedBefore = /^manifest-.*\.json$/.test(name);
    await bundle();
    if (existsSync(join(outDir, 'data')) !== copiedBefore) differences.push(name);
    rmSync(path);
  }
  assert.deepEqual(differences, ['manifest-.json', 'manifest-x.json', 'manifest-03.json']);
  assert.ok(logger.hasWarned, 'Missing local data must trigger the warning checked below');
  assert.equal(readFileSync(join(outDir, 'data/v3/lists.bin'), 'utf8'), 'local shard');

  writeFileSync(join(data, MANIFEST_FILE), JSON.stringify({ version: 'v3', format: 3, avgLength: 1 }));
  process.env.VITE_DATA_BASE = external;
  const server = await uiServer(t);
  assert.equal((await server.ssrLoadModule('/src/config.ts')).DATA_BASE, external);
  await bundle();
  assert.ok(!existsSync(join(outDir, 'data')));
  const chunkHasBase = () => readdirSync(join(outDir, 'assets')).some((name) =>
    name.endsWith('.js') && readFileSync(join(outDir, 'assets', name), 'utf8').includes(external));
  assert.ok(chunkHasBase());
  process.env.EXPLORER_DATA = join(root, 'missing');
  process.env.VITE_DATA_BASE = external.slice(0, -1);
  logger.hasWarned = false;
  await bundle();
  assert.equal(logger.hasWarned, false);
  assert.ok(!existsSync(join(outDir, 'data')));
  assert.ok(chunkHasBase());
  for (const page of ['index.html', 'search/index.html', '404.html']) assert.ok(existsSync(join(outDir, page)));
  const bytes = readdirSync(outDir, { recursive: true, withFileTypes: true })
    .filter((file) => file.isFile())
    .reduce((size, file) => size + statSync(join(file.parentPath, file.name)).size, 0);
  t.diagnostic(`External build size: ${bytes} bytes`);
  assert.ok(bytes < 1_500_000);
  await assert.rejects(build({
    configFile, envDir: root, build: { write: false }, logLevel: 'silent',
    plugins: [{ name: 'remove-data-base', renderChunk: (code) => code.replaceAll(external, DATA_BASE) }],
  }), /No JavaScript chunk uses VITE_DATA_BASE/);
  process.env.VITE_DATA_BASE = '//host/path';
  await assert.rejects(bundle, /VITE_DATA_BASE/);
});

test('built HTML pages include the hostname-gated Cloudflare Web Analytics loader without an unguarded script tag', async (t) => {
  const root = mkdtempSync(join(tmpdir(), 'explorer-analytics-'));
  const outDir = join(root, 'dist');
  const before = process.env.VITE_DATA_BASE;
  t.after(() => {
    rmSync(root, { recursive: true, force: true });
    if (before === undefined) delete process.env.VITE_DATA_BASE;
    else process.env.VITE_DATA_BASE = before;
  });
  process.env.VITE_DATA_BASE = external;
  await build({
    configFile, envDir: root, build: { outDir, emptyOutDir: true }, logLevel: 'silent',
  });
  for (const page of ['index.html', 'search/index.html', '404.html']) {
    const html = readFileSync(join(outDir, page), 'utf8');
    assert.doesNotMatch(html, /<script\b[^>]*\bsrc\s*=\s*["']?[^"'>]*cloudflareinsights\.com/i, page);
    assert.doesNotMatch(html, /<script\b[^>]*\bdata-cf-beacon\b/i, page);
    const head = html.match(/<head>([\s\S]*?)<\/head>/i)?.[1] ?? '';
    const inlineScripts = [...head.matchAll(/<script>([\s\S]*?)<\/script>/gi)].map((m) => m[1]);
    const loader = inlineScripts.find((code) => code.includes('cloudflareinsights.com'));
    assert.ok(loader, `Expected inline Cloudflare Web Analytics loader in ${page}`);
    assert.ok(loader.includes("location.hostname !== 'ref.formspec.org'"), page);
    assert.ok(loader.includes('26cb6307c7324d39a74b7d94fbd4066c'), page);
    const runLoader = (hostname: string) => {
      const appended: { tag: string; type?: string; src?: string; attrs: Record<string, string> }[] = [];
      const document = {
        createElement: (tag: string) => {
          const attrs: Record<string, string> = {};
          return { tag, attrs, setAttribute: (k: string, v: string) => { attrs[k] = v; } };
        },
        head: { appendChild: (el: (typeof appended)[number]) => appended.push(el) },
      };
      runInNewContext(loader, { location: { hostname }, document });
      return appended;
    };
    assert.deepEqual(runLoader('localhost'), [], page);
    assert.deepEqual(runLoader('ref.formspec.org.example.com'), [], page);
    const prod = runLoader('ref.formspec.org');
    assert.equal(prod.length, 1, page);
    assert.equal(prod[0].tag, 'script', page);
    assert.equal(prod[0].type, 'module', page);
    assert.equal(prod[0].src, 'https://static.cloudflareinsights.com/beacon.min.js', page);
    assert.equal(prod[0].attrs['data-cf-beacon'], '{"token":"26cb6307c7324d39a74b7d94fbd4066c"}', page);
  }
});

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
    configFile,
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

test('the line on tapping the house sits right above it, and nothing but the search comes before the house', () => {
  const [home, house] = ['home', 'house'].map((name) => readFileSync(new URL(`./src/${name}.tsx`, import.meta.url), 'utf8'));
  assert.match(house, /<p class="hint">Tap anything in the house\.<\/p>\s*<svg class="house"/);
  const page = home.slice(home.indexOf('<div class="front">'));
  assert.ok(page.indexOf('<SearchBox') < page.indexOf('<House />'));
  assert.ok(page.indexOf('<House />') < page.indexOf('<Scope />'));
});
