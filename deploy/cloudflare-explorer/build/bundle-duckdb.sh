#!/usr/bin/env bash
# Bundle the DuckDB-Wasm engine entry (build/duckdb-engine-entry.js) into a
# single, dependency-free ES module and vendor the wasm/worker binaries
# alongside it, all under precomputed/vendor/duckdb-wasm/ so build/upload.sh
# picks them up.
#
# Why bundle at all: @duckdb/duckdb-wasm's published dist/duckdb-browser.mjs
# leaves `apache-arrow` as an external bare specifier (meant to be resolved
# by a consumer's bundler at build time). Serving that file to the browser
# directly -- there is no bundler at runtime, only the R2-backed static
# file server -- fails with "Failed to resolve module specifier
# 'apache-arrow'". esbuild inlines it into one flat module instead.
#
# Why NOT under public/: the mvp/eh .wasm files are 34-39MB, over the 25MiB
# Workers Static Assets per-file limit. Everything here is served through
# the Worker's /data/* R2 range-proxy instead (see src/worker.js).
set -euo pipefail

cd "$(dirname "$0")/.."

OUT_DIR="precomputed/vendor/duckdb-wasm"
DIST_DIR="node_modules/@duckdb/duckdb-wasm/dist"

mkdir -p "$OUT_DIR"

npx esbuild build/duckdb-engine-entry.js \
  --bundle --format=esm --platform=browser \
  --outfile="$OUT_DIR/duckdb-engine.mjs"

cp "$DIST_DIR/duckdb-mvp.wasm" "$OUT_DIR/"
cp "$DIST_DIR/duckdb-eh.wasm" "$OUT_DIR/"
cp "$DIST_DIR/duckdb-browser-mvp.worker.js" "$OUT_DIR/"
cp "$DIST_DIR/duckdb-browser-eh.worker.js" "$OUT_DIR/"

# Emit root LICENSE, NOTICE, and bundled third-party notices for both Worker
# static assets (public/) and the R2-served DuckDB-Wasm vendor directory.
cp "../../LICENSE" "public/LICENSE.txt"
cp "../../NOTICE" "public/NOTICE.txt"
cp "../../LICENSE" "$OUT_DIR/LICENSE.txt"
cp "../../NOTICE" "$OUT_DIR/NOTICE.txt"

node - <<'NODE'
const fs = require('node:fs');
const path = require('node:path');
const pkg = JSON.parse(fs.readFileSync('package.json', 'utf8'));
const deps = Object.keys(pkg.dependencies || {}).sort();
const parts = ['Third-Party Runtime Licenses (RefSpec Explorer)', '===============================================', ''];
for (const dep of deps) {
  const dir = path.join('node_modules', ...dep.split('/'));
  const pkgPath = path.join(dir, 'package.json');
  if (!fs.existsSync(pkgPath)) continue;
  const meta = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  const lic = typeof meta.license === 'string' ? meta.license : (meta.license?.type || 'SEE LICENSE FILE');
  parts.push(`## ${dep}@${meta.version || 'unknown'} (${lic})`);
  for (const name of ['LICENSE', 'LICENSE.md', 'LICENSE.txt', 'LICENSE-APACHE', 'LICENSE-MIT']) {
    const p = path.join(dir, name);
    if (fs.existsSync(p)) {
      parts.push(fs.readFileSync(p, 'utf8').trim());
      break;
    }
  }
  for (const name of ['NOTICE', 'NOTICE.md', 'NOTICE.txt']) {
    const p = path.join(dir, name);
    if (fs.existsSync(p)) {
      parts.push('', '### NOTICE', fs.readFileSync(p, 'utf8').trim());
      break;
    }
  }
  parts.push('', '---', '');
}
const text = parts.join('\n');
fs.mkdirSync('public/assets/vendor', { recursive: true });
fs.writeFileSync('public/assets/vendor/third-party-licenses.txt', text, 'utf8');
fs.writeFileSync('precomputed/vendor/duckdb-wasm/third-party-licenses.txt', text, 'utf8');
NODE

echo "vendored:"
ls -la "$OUT_DIR"
