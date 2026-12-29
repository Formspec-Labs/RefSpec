// GovInfo first pages from read_enacted(). Several laws can start on the same page.
// Keep this lookup in its own chunk so only a Stat. citation loads it.
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';

// Refresh only when the pinned GovInfo source changes, from this directory:
// xz -dc ../../../research/evidence/public-laws-2026-12-27/laws.tsv.xz | cut -f1,3 | gzip -n9 > statutes.tsv.gz
const rows = gunzipSync(readFileSync(new URL('./statutes.tsv.gz', import.meta.url))).toString();
const pages: Record<string, string[]> = {};
for (const row of rows.split('\n')) {
  const [law, page] = row.split('\t');
  const match = page?.match(/^(\d+) Stat\. (\d+)$/);
  if (match) (pages[`${match[1]}-${match[2]}`] ??= []).push(`law/${law}`);
}
export default pages;
