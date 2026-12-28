// GovInfo first pages from read_enacted(). Several laws can start on the same page.
// Keep this lookup in its own chunk so only a Stat. citation loads it.
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const source = new URL('../../../research/evidence/public-laws-2026-12-27/laws.tsv.xz', import.meta.url);
const rows = execFileSync('xz', ['-dc', fileURLToPath(source)], { encoding: 'utf8', maxBuffer: 16 << 20 });
const pages: Record<string, string[]> = {};
for (const row of rows.split('\n')) {
  const [law, , page] = row.split('\t', 3);
  const match = page?.match(/^(\d+) Stat\. (\d+)$/);
  if (match) (pages[`${match[1]}-${match[2]}`] ??= []).push(`law/${law}`);
}
export default pages;
