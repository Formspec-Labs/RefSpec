// The same Federal Register release as read_registry. Vite embeds only the two key columns.
import { readFileSync } from 'node:fs';

const source = new URL('../../../tests/fixtures/federal_register_native_controls/fr-agencies-2026-12-05.json', import.meta.url);
const rows: { id: number; slug: string }[] = JSON.parse(readFileSync(source, 'utf8'));
export default Object.fromEntries(rows.map(({ id, slug }) => [id, slug])) as Record<string, string>;
