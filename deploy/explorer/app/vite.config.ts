import { cpSync, createReadStream, existsSync, mkdirSync, readdirSync } from 'node:fs';
import { join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, normalizePath } from 'vite';
import { isExternalDataBase, resolveDataBase } from './src/config.ts';

const root = fileURLToPath(new URL('./', import.meta.url));

// Vite uses absolute IDs with forward slashes, even when launched from another directory.
const lookups = new Map<string, () => Promise<{ default: unknown }>>([
  [normalizePath(fileURLToPath(new URL('./agencies.ts', import.meta.url))), () => import('./agencies.ts')],
  [normalizePath(fileURLToPath(new URL('./statutes.ts', import.meta.url))), () => import('./statutes.ts')],
]);

const ROUTES = ['search', 'record', 'lists', 'list', 'about', 'agency', 'writes', 'rules', 'why', 'code', 'law', 'names', 'idea', 'read', 'path', 'connect'];
const data = process.env.EXPLORER_DATA ?? join(root, 'site-data');

export default defineConfig({
  root,
  oxc: { jsx: { runtime: 'automatic', importSource: 'preact' } },
  build: { target: 'es2023', assetsInlineLimit: 0 },
  plugins: [
    {
      name: 'explorer-files',
      configResolved(config) {
        // Inline the normalized value in the client, including the trailing slash.
        config.env.VITE_DATA_BASE = resolveDataBase(config.env.VITE_DATA_BASE);
      },
      load(id) {
        return lookups.get(id)?.().then((table) => `export default ${JSON.stringify(table.default)}`);
      },
      generateBundle(_, bundle) {
        const dataBase = this.environment.config.env.VITE_DATA_BASE;
        if (isExternalDataBase(dataBase) && !Object.values(bundle).some(
          (entry) => entry.type === 'chunk' && entry.code.includes(dataBase),
        )) this.error(`No JavaScript chunk uses VITE_DATA_BASE=${dataBase}`);
      },
      // The dev server reads the data where the builder left it.
      configureServer(server) {
        server.middlewares.use('/data', (request, response, next) => {
          const file = join(data, normalize(decodeURIComponent(request.url!.split('?')[0])));
          if (existsSync(file)) createReadStream(file).pipe(response);
          else next();
        });
      },
      // Each address gets its own copy of the page, so a static host answers 200 without rewrite rules.
      writeBundle({ dir }) {
        for (const route of ROUTES) {
          mkdirSync(join(dir!, route), { recursive: true });
          cpSync(join(dir!, 'index.html'), join(dir!, route, 'index.html'));
        }
        cpSync(join(dir!, 'index.html'), join(dir!, '404.html'));
        if (isExternalDataBase(this.environment.config.env.VITE_DATA_BASE)) return;
        const built = existsSync(data) && readdirSync(data, { withFileTypes: true })
          .some((file) => file.isFile() && /^manifest-(0|[1-9][0-9]*)\.json$/.test(file.name));
        if (built) cpSync(data, join(dir!, 'data'), { recursive: true });
        else this.warn(`No data at ${data}. Build it first, or set EXPLORER_DATA.`);
      },
    },
  ],
});
