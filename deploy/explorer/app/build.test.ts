import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'vite';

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
