import type { ComponentChildren } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { manifest } from './data.ts';
import { count } from './words.ts';

export const url = {
  search: (q: string, list = '') => `/search/?q=${encodeURIComponent(q)}${list && `&in=${list}`}`,
  record: (key: string) => `/record/?id=${encodeURIComponent(key).replaceAll('%2F', '/')}`,
  list: (slug: string, page = 0) => `/list/?id=${slug}${page ? `&page=${page + 1}` : ''}`,
};

export type Loaded<T> = { state: 'wait' } | { state: 'failed'; retry: () => void } | { state: 'ready'; value: T };

/** Loads for the given inputs. An answer to an earlier question is dropped. */
export function useLoad<T>(load: () => Promise<T>, inputs: unknown[]): Loaded<T> {
  const [turn, setTurn] = useState(0);
  const [found, setFound] = useState<Loaded<T>>({ state: 'wait' });
  useEffect(() => {
    let current = true;
    setFound({ state: 'wait' });
    load().then(
      (value) => current && setFound({ state: 'ready', value }),
      () => current && setFound({ state: 'failed', retry: () => setTurn((n) => n + 1) }),
    );
    return () => void (current = false);
  }, [...inputs, turn]);
  return found;
}

export function Wait<T>({ on, children }: { on: Loaded<T>; children: (value: T) => ComponentChildren }) {
  if (on.state === 'wait') return <p class="wait" role="status">Loading</p>;
  if (on.state === 'failed')
    return (
      <div class="note" role="alert">
        <p>This part did not load. Check your connection, then try again.</p>
        <button type="button" onClick={on.retry}>Try again</button>
      </div>
    );
  return <>{children(on.value)}</>;
}

export function useTitle(title: string) {
  useEffect(() => void (document.title = title ? `${title} | RefSpec` : 'RefSpec: look up US government names, codes and subjects'), [title]);
}

export function SearchBox({ value = '', big = false, list = '' }: { value?: string; big?: boolean; list?: string }) {
  return (
    <form class={big ? 'search big' : 'search'} role="search" action="/search/">
      <input
        type="search" name="q" key={value} defaultValue={value} required autocomplete="off" autocapitalize="off" spellcheck={false}
        aria-label={list ? `Search ${manifest.lists.find((l) => l.slug === list)?.name}` : 'Search every list'}
        placeholder={list ? 'Search this list' : big ? 'A name, a code, a law or a subject' : 'Search every list'}
      />
      {list && <input type="hidden" name="in" value={list} />}
      <button type="submit">Search</button>
    </form>
  );
}

export interface Line { key: string; label: string; code?: string | 0 | null; part?: string | null; list?: string; links?: number; status?: string | null; note?: string }

/** Codes that only repeat the address of a library record are noise beside its name. */
const PLAIN = new Set(['lcsh', 'mesh', 'law']);

export function Lines({ rows, start = 60 }: { rows: Line[]; start?: number }) {
  const [shown, setShown] = useState(start);
  return (
    <>
      <ul class="lines">
        {rows.slice(0, shown).map((row) => (
          <li key={row.key}>
            <a href={url.record(row.key)}>
              {row.code && !PLAIN.has(row.key.split('/')[0]) && row.code !== row.label && <code>{row.code}</code>}
              <span class="label">{row.label}</span>
              {row.part && <span class="part">{row.part}</span>}
            </a>
            {(row.list || row.note || row.status) && (
              <span class="where">{[row.list, row.note, row.status].filter(Boolean).join(' · ')}</span>
            )}
          </li>
        ))}
      </ul>
      {rows.length > shown && (
        <button type="button" class="more" onClick={() => setShown(shown + 500)}>
          Show {count(Math.min(500, rows.length - shown))} more of {count(rows.length)}
        </button>
      )}
    </>
  );
}
