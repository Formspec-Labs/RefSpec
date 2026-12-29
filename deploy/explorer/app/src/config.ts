export function resolveDataBase(envValue?: string): string {
  const base = envValue?.trim() || '/data/';
  const invalid = new Error('VITE_DATA_BASE must be a root-relative path or HTTP(S) URL ' +
    'without credentials, query, fragment or parent segments');
  // Check raw text first. URL normalizes parent segments and reports an empty search for a bare '?'.
  if (/[?#\\\x00-\x1f\x7f]/.test(base) || /\/(?:\.|%2e){2}(?:\/|$)/i.test(base)) throw invalid;
  if (base.startsWith('/')) {
    if (base.includes('//') || base.includes('..')) throw invalid;
    return base.endsWith('/') ? base : base + '/';
  }
  if (!/^https?:\/\/[^/@]+(?:\/|$)/i.test(base)) throw invalid;
  let url: URL;
  try {
    url = new URL(base);
  } catch {
    throw invalid;
  }
  if (url.username || url.password || url.search || url.hash) throw invalid;
  if (!url.pathname.endsWith('/')) url.pathname += '/';
  return url.href;
}

export function isExternalDataBase(base?: string): boolean {
  return !resolveDataBase(base).startsWith('/');
}

export const DATA_BASE = resolveDataBase(import.meta.env?.VITE_DATA_BASE);
