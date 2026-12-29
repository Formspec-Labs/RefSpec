export function resolveDataBase(envValue?: string): string {
  const base = envValue?.trim() || '/data/';
  return base.endsWith('/') ? base : base + '/';
}

export function isExternalDataBase(base: string): boolean {
  return /^https?:\/\//i.test(base);
}

export const DATA_BASE = resolveDataBase(import.meta.env?.VITE_DATA_BASE);
