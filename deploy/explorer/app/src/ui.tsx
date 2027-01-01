import type { ComponentChildren } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { listNumber, manifest, type List } from './data.ts';
import { classifyRefSpecRoute, trackClientError, trackResultClick } from './telemetry.ts';
import { COLLECTIONS, count, many, QUESTIONS, type Question as Asked } from './words.ts';

export const url = {
  search: (q: string, list = '') => `/search/?q=${encodeURIComponent(q)}${list && `&in=${list}`}`,
  record: (key: string) => `/record/?id=${encodeURIComponent(key).replaceAll('%2F', '/')}`,
  idea: (key: string) => `/idea/?id=${key}`,
  path: (from = '', to = '') => {
    const params = new URLSearchParams();
    if (from) params.set('from', from);
    if (to) params.set('to', to);
    return '/path/' + (params.size ? '?' + params.toString().replaceAll('%2F', '/') : '');
  },
  connect: (a: string, b = '') => `/connect/?a=${encodeURIComponent(a)}${b && `&b=${encodeURIComponent(b)}`}`.replaceAll('%2F', '/'),
  list: (slug: string, page = 0) => `/list/?id=${slug}${page ? `&page=${page + 1}` : ''}`,
};

export type Loaded<T> = { state: 'wait' } | { state: 'failed' } | { state: 'ready'; value: T };

/** Loads for the given inputs. An answer to an earlier question is dropped. */
export function useLoad<T>(load: (isCurrent: () => boolean) => Promise<T>, inputs: unknown[]): Loaded<T> {
  const [found, setFound] = useState<Loaded<T>>({ state: 'wait' });
  useEffect(() => {
    let current = true;
    setFound({ state: 'wait' });
    load(() => current).then(
      (value) => { if (current) setFound({ state: 'ready', value }); },
      (err: unknown) => {
        if (!current) return;
        setFound({ state: 'failed' });
        const route_template = typeof location !== 'undefined' ? classifyRefSpecRoute(location.pathname, location.search).route_template : '';
        const name = (err as { name?: unknown } | null)?.name;
        trackClientError({
          surface: route_template === '/' ? 'home' : route_template.split('/')[1] || 'load',
          route_template,
          status: typeof name === 'string' && name ? name : 'Error',
        });
      },
    );
    return () => void (current = false);
  }, inputs);
  return found;
}

export function Wait<T>({ on, children }: { on: Loaded<T>; children: (value: T) => ComponentChildren }) {
  if (on.state === 'wait') return <p class="quiet" role="status">Loading</p>;
  if (on.state === 'failed')
    return (
      <div class="note stop" role="alert">
        <p>This part did not load. Check your connection, then try again.</p>
        {/* A page left open across an update asks for files that are gone. A reload finds the new ones. */}
        <button type="button" class="more" onClick={() => location.reload()}>Try again</button>
      </div>
    );
  return <>{children(on.value)}</>;
}

export function useTitle(title: string) {
  useEffect(() => void (document.title = title ? `${title} | RefSpec` : 'RefSpec: look up US government names, codes and subjects'), [title]);
}

// Lucide icons, ISC license.
const ICONS: Record<string, string> = {
  agencies: 'M3 22h18M6 18v-7M10 18v-7M14 18v-7M18 18v-7M12 2l8 5H4z',
  laws: 'm16 16 3-8 3 8c-.9.7-1.9 1-3 1s-2.1-.3-3-1ZM2 16l3-8 3 8c-.9.7-1.9 1-3 1s-2.1-.3-3-1ZM7 21h10M12 3v18M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2',
  regulations: 'M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7ZM14 2v5h6M8 13h8M8 17h8',
  subjects: 'M12.6 2.6A2 2 0 0 0 11.2 2H4a2 2 0 0 0-2 2v7.2a2 2 0 0 0 .6 1.4l8.7 8.7a2.4 2.4 0 0 0 3.4 0l6.600-6.600a2.400 2.400 0 0 0 0-3.400zM7.500 7.500h.01',
  codes: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
  ids: 'M4 9h16M4 15h16M10 3 8 21M16 3l-2 18',
  world: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20M12 2a14.500 14.500 0 0 0 0 20 14.500 14.500 0 0 0 0-20M2 12h20',
  link: 'M9 5a3 3 0 1 1-6 0 3 3 0 0 1 6 0M21 19a3 3 0 1 1-6 0 3 3 0 0 1 6 0M9 5h5a3.500 3.500 0 0 1 0 7h-4a3.500 3.500 0 0 0 0 7h5',
  ok: 'm4 12 5 5L20 6',
};
export const Icon = ({ name }: { name: string }) => <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[name]} /></svg>;
/** Some names take no article, such as "Public Law 115-232", "Billy's Law", and "Kristen's Act". */
export const actArticle = (name: string) => (/^Public Law|['’]s (?:Act|Law)\b/.test(name) ? '' : 'the ');
export const Act = ({ act: [key, name, also, , within] }: { act: [string, string, string, unknown?, string?] }) => (
  <>{actArticle(name)}<a href={url.record(key)}>{name}</a>{also && <>, also called {/^Title |^[A-Z]+$|['’]s (?:Act|Law)\b/.test(also) ? '' : 'the '}{also}</>}{within && <> (part of {actArticle(within)}{within})</>}</>
);

export const Says = ({ children }: { children: ComponentChildren }) => <span class="ok"><Icon name="ok" /><span>{children}</span></span>;

export function SearchBox({ value = '', label, action = '/search/', go = 'Search', list = '' }: { value?: string; label: string; action?: string; go?: string; list?: string }) {
  return (
    <form role="search" action={action}>
      <input type="search" name="q" key={value} defaultValue={value} required autocomplete="off" autocapitalize="off" spellcheck={false} aria-label={label} placeholder={label} />
      {list && <input type="hidden" name="in" value={list} />}
      <button type="submit">{go}</button>
    </form>
  );
}

export function Section({ title, side, children }: { title: ComponentChildren; side?: ComponentChildren; children: ComponentChildren }) {
  return (
    <section class="section">
      <div class="head"><h2>{title}</h2>{side && <p class="quiet">{side}</p>}</div>
      {children}
    </section>
  );
}

/** Keep long groups readable without hiding the remaining links. */
export function Preview<T>({ items, label = '', children }: {
  items: T[]; label?: string; children: (item: T) => ComponentChildren;
}) {
  const [all, setAll] = useState(false);
  return (
    <>
      {(all ? items : items.slice(0, 12)).map(children)}
      {items.length > 12 && <button type="button" class="more" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? 'Show fewer' : `Show all ${count(items.length)}`}{label && ` ${label}`}
      </button>}
    </>
  );
}

export interface Line { key: string; id?: string; label: string; code?: string | 0 | null; part?: string | null; note?: ComponentChildren; onPick?: () => void }

/** Codes that only repeat the address of a library record are noise beside its name. */
const PLAIN = new Set(['lcsh', 'mesh', 'law', 'usc', 'fast', 'eurovoc']);
/** Wide capitals need more room than the same number of lowercase letters on a phone. */
export const wideHeading = (name: string) => /\p{Lu}{11,}/u.test(name) || /\p{L}{17,}/u.test(name);

/** Library headings write their subdivisions with two hyphens. */
export const lined = (label: string, key?: string) => (key?.startsWith('law/') ? label : label.replaceAll('--', ' › '));
const said = (row: Line) => Boolean(row.code) && !PLAIN.has(row.key.split('/')[0]) && row.code !== row.label;

export const rowItem = (row: Line) => (
  <li key={row.id ?? `${row.key}\0${row.label}`}>
    <a class="row" href={url.record(row.key)} onClick={row.onPick}>
      <b>{lined(row.label, row.key)}</b>{said(row) && <>{' '}<code>{row.code}</code></>}
      {row.part && <small>{row.part}</small>}
      {row.note}
    </a>
  </li>
);

/** Ruled rows. Shows a few, then the rest in steps, so that a list of thousands stays quick. */
export function Rows({ rows, start = 8, resultKind, enginePath }: { rows: Line[]; start?: number; resultKind?: string; enginePath?: string }) {
  const [shown, setShown] = useState(rows.length <= start + 1 ? rows.length : start);
  const left = rows.length - shown;
  const render = resultKind
    ? (row: Line, i: number) => rowItem({
      ...row,
      onPick: () => trackResultClick({
        item_id: row.key,
        result_kind: resultKind === 'record' ? (row.key.split('/')[0] || 'record') : resultKind,
        rank: i + 1,
        engine_path: enginePath,
      }),
    })
    : rowItem;
  return (
    <>
      <ul class="rows">
        {rows.slice(0, shown).map(render)}
      </ul>
      {left > 0 && (
        <button type="button" class="more" onClick={() => setShown(shown + 200)}>
          Show {left > 200 ? `200 more (${count(left)} left on this page)` : `${count(left)} more`}
        </button>
      )}
    </>
  );
}

export const Kind = ({ list, more }: { list: List; more?: string | null }) => (
  <small class="kind"><Icon name={list.collection} /><span>{[list.name, more].filter(Boolean).join('. ')}</span></small>
);

const Question = ({ path, icon, ask, hint }: Asked) => <a class="q" href={path}><Icon name={icon} /><b>{ask}</b><small>{hint}</small></a>;

/** Asks a question of one group of lists. The first ones are about everyday things, for someone new here. */
export const Questions = () => (
  <div class="qs">
    {QUESTIONS.slice(0, 2).map((q) => <Question {...q} />)}
    <a class="q" href="/connect/"><Icon name="link" /><b>How are these two connected?</b><small>Such as the EPA and the Clean Water Act of 1977: 106 regulations</small></a>
    {QUESTIONS.slice(2).map((q) => <Question {...q} />)}
    <a class="q" href="/read/"><Icon name="subjects" /><b>What is this text about?</b><small>Paste any text to find its subjects, its agencies and the laws it cites</small></a>
  </div>
);

export function Collections() {
  const sizes = COLLECTIONS.map(([id]) => manifest.lists.filter((l) => l.collection === id).reduce((sum, l) => sum + l.count, 0));
  const size = (slug: string) => count(manifest.lists[listNumber(slug)]?.count ?? 0);
  const regulations = `${size('cfr')} parts of the Code of Federal Regulations (CFR), ${size('omb-form')} government forms, and a few code lists`;
  return (
    <ul class="rows">
      {COLLECTIONS.map(([id, name, about], i) => (
        <li>
          <a class="thing" href={`/lists/?in=${id}`}>
            <span><b>{name}</b><small>{id === 'regulations' ? regulations : about}</small></span>
            <span>{id === 'ids' ? many(sizes[i], 'kind') : many(sizes[i], 'record')}</span>
          </a>
        </li>
      ))}
    </ul>
  );
}
