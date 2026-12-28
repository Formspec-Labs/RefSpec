import { liveResolveRefSpecKey, type LiveResolveMatch } from './ddkLive.ts';
import { citation, place as filed, tokens } from './text.ts';

export type Group =
  | 'use' | 'usedfor' | 'parent' | 'children' | 'same' | 'close' | 'wider' | 'tighter' | 'nearby' | 'group'
  | 'broader' | 'narrower' | 'related' | 'members' | 'subjects' | 'regulations' | 'cfrtitles' | 'writers'
  | 'accounts' | 'holders' | 'authority' | 'allows' | 'spans' | 'spanned' | 'cites' | 'citedby' | 'writes' | 'writtenby'
  | 'runby' | 'forms' | 'changed' | 'changedby' | 'ended' | 'endedby' | 'restored' | 'restoredby';

export interface List {
  slug: string; collection: string; rights: string; publisher: string; name: string; about: string;
  source: string; date: string; count: number; pages: string[]; roots: number; parts: number;
  best: [local: string, label: string, code: string | null][];
}
export type Source = [kind: 'stated' | 'review' | 'rule', text: string, date: string];
export interface Manifest {
  version: string; atlas: string; release: string; count: number; links: number; names: number;
  firsts: number[]; words: string[]; lists: List[]; sources: Source[]; between: [number, number, number][];
  ties: string;
  ideas: { at: string; count: number; perFile: number; keyFiles: number };
}
/** One line in a list of results. */
export interface Title {
  local: string; label: string; list: number; code: string | null; links: number; part: string | null; status: string | null;
}
export type Neighbor = [list: number, local: string, label: string, code: string | 0];
export type Ref = [key: string, label: string];
export interface AgencyEvent {
  date: string; from: Ref[]; to: [string, string, string | null][]; why: string[]; basis: string | null; records: [string, string][];
  /** The registry says that the change closed no agency: the old ones still publish while their work moves. */
  open?: boolean;
}
/** A place that text moved from or to, its record if there is one, and whether it was a note there, and on this page. */
export type Move = [title: string | number, section: string, local: string | null, note: boolean, here: boolean];
export interface Extra {
  fr?: number; events?: AgencyEvent[]; names?: [name: string, places: [string, string][], cite?: [volume: number, page: number] | null][]; no?: [string, string][]; codes?: [string, string][];
  lcnaf?: [string, string | null]; basis?: string; unmatched?: string;
  /** The day a public law was made and its page in the Statutes at Large. Either can be missing. */
  act?: [date: string, page: string];
  sections?: any[]; unheld?: string[]; wrote?: [section: string, act: string | null, name: string][]; moved?: [section: string, act: string | null, old: string, parts: number, name: string][];
  before?: [key: string, name: string, code: string | null, act: string | null, old: string, parts: number][]; state?: string; subs?: string[]; years?: [number, number][]; laws?: any[]; from?: Move[];
  to?: Move[]; prev?: string; next?: string; section?: string; title?: number; chapters?: string[];
  pattern?: string; examples?: string[]; usage?: string; sources?: string[];
  /** The last edition with a CFR part that is not in force, or the date of the index that alone names it. */
  gone?: string; indexed?: boolean;
  authority?: [text: string, scope: string | null, origin: string | null, date: string];
  signed?: string; president?: string; cite?: string; closed?: [date: string, scope: string, url: string];
  /** The laws that an agency's rules cite most, each with the number of its parts that cite it. */
  behind?: [key: string, label: string, parts: number][];
  requests?: [reference: string, status: string | null, concluded: string | null, expires: string | null][]; in2001?: boolean;
  /** The office a form's agency code names, when the Federal Register lists only the department around it. */
  office?: string;
}
export interface Item {
  l: number; k: string; n: string; c?: string; p?: string; d?: string; o?: string[]; s?: string; g?: string; u?: string;
  a?: [string, string?][]; m?: string[]; e?: [Group, number[], Neighbor[]][]; x?: Extra;
}
export type Definition = [local: string, label: string, pattern: string | null, examples: string[]];
export type Row = [local: string, label: string, code: string | null, part: string | null, links: number];

const NAMES_PER_FILE = 256;
const KEY_FILES = 2048;
const BASE = '/data/';

export let manifest: Manifest;
const numbers = new Map<string, number>();

export async function start() {
  // The name carries the format, so that a page a browser kept from before a change of format stops instead of misreading.
  const response = await fetch(`${BASE}manifest-2.json`, { cache: 'no-cache' });
  if (!response.ok) throw new Error(`manifest: ${response.status}`);
  manifest = await response.json();
  manifest.lists.forEach((list, i) => numbers.set(list.slug, i));
}

export const listNumber = (slug: string) => numbers.get(slug) ?? -1;
export const listOf = (key: string) => manifest.lists[listNumber(key.slice(0, key.indexOf('/')))];

const held = new Map<string, Promise<ArrayBuffer>>();

/** One gzip data file. Recent files stay in memory; a failed one is asked for again. */
export function bytes(name: string): Promise<ArrayBuffer> {
  let file = held.get(name);
  if (file) held.delete(name);
  else {
    file = fetch(`${BASE}${manifest.version}/${name}.bin`).then((response) => {
      if (!response.ok || !response.body) throw new Error(`${name}: ${response.status}`);
      return new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    });
    file.catch(() => held.delete(name));
  }
  held.set(name, file);
  if (held.size > 400) held.delete(held.keys().next().value!);
  return file;
}

export const json = async <T>(name: string): Promise<T> => JSON.parse(new TextDecoder().decode(await bytes(name)));

/** Position of the last value that is not after the target. */
function place<T>(sorted: T[], target: T): number {
  let low = 0;
  let high = sorted.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (sorted[middle] <= target) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}

export async function titles(numbers: number[]): Promise<Title[]> {
  const files = [...new Set(numbers.map((n) => Math.floor(n / NAMES_PER_FILE)))];
  const blocks = new Map(await Promise.all(files.map(async (f) => [f, await json<any[]>(`t/${f}`)] as const)));
  return numbers.map((n) => {
    const [local, label, list, code, links, part, status] = blocks.get(Math.floor(n / NAMES_PER_FILE))![n % NAMES_PER_FILE];
    return { local, label, list, code, links, part, status };
  });
}

/** Every number that a file of sorted (hash, check, number) rows holds for one text. */
export function under([hash, check]: [number, number], file: ArrayBuffer): number[] {
  const table = new Uint32Array(file);
  let low = 0;
  let high = table.length / 3;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (table[middle * 3] < hash) low = middle + 1;
    else high = middle;
  }
  const found = [];
  for (; low * 3 < table.length && table[low * 3] === hash; low++) if (table[low * 3 + 1] === check) found.push(table[low * 3 + 2]);
  return found;
}

/** The numbers of the records with exactly this address, name or code. */
async function hashed(text: string): Promise<number[]> {
  const at = filed(text);
  return under(at, await bytes(`k/${at[0] % KEY_FILES}`));
}

export async function record(key: string): Promise<Item | null> {
  for (const n of await hashed(key)) {
    const file = place(manifest.firsts, n);
    const item = (await json<Item[]>(`d/${file}`))[n - manifest.firsts[file]];
    if (item && `${manifest.lists[item.l].slug}/${item.k}` === key) return item;
  }
  return null;
}

/** Optional live exact-key lookup via `POST /api/resolve`; returns `null` when offline so callers fall back to static hashes. */
export async function resolveKeyLive(
  dataset: string,
  key: string | number | (string | number)[],
  options: { indexName?: string; fields?: string[]; keyEncoding?: 'raw' | 'at' | 'hex' | 'colon' } = {},
): Promise<LiveResolveMatch[] | null> {
  return liveResolveRefSpecKey(dataset, key, options);
}

interface Words { head: [string, number, number][]; starts: number[]; body: Uint8Array }
const wordFiles = new WeakMap<ArrayBuffer, Words>();

async function words(file: number): Promise<Words> {
  const buffer = await bytes(`w/${file}`);
  let found = wordFiles.get(buffer);
  if (!found) {
    const size = new DataView(buffer).getUint32(0, true);
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
    const starts = [0];
    for (const [, , length] of head) starts.push(starts[starts.length - 1] + length);
    wordFiles.set(buffer, (found = { head, starts, body: new Uint8Array(buffer, 4 + size) }));
  }
  return found;
}

function unpack({ starts, body }: Words, at: number, into: Set<number>) {
  let value = 0;
  let gap = 0;
  let shift = 0;
  for (let i = starts[at]; i < starts[at + 1]; i++) {
    gap |= (body[i] & 127) << shift;
    shift += 7;
    if (body[i] < 128) {
      into.add((value += gap));
      gap = shift = 0;
    }
  }
}

/** The word as typed, with its plural or singular. */
function forms(word: string): string[] {
  if (word.length < 4 || /\d/.test(word)) return [word];
  if (word.endsWith('ies')) return [word, `${word.slice(0, -3)}y`];
  if (word.endsWith('s') && !word.endsWith('ss')) return [word, word.slice(0, -1), ...(word.endsWith('es') ? [word.slice(0, -2)] : [])];
  return [word, `${word}s`, `${word}es`, ...(word.endsWith('y') ? [`${word.slice(0, -1)}ies`] : [])];
}

const PREFIX_FILES = 3;

/** Records that hold a word. With `open`, also longer words that start with it. */
async function holding(word: string, open: boolean): Promise<Set<number>> {
  const found = new Set<number>();
  await Promise.all(
    forms(word).map(async (form) => {
      const file = await words(Math.max(0, place(manifest.words, form)));
      const at = file.head.findIndex(([w]) => w === form);
      if (at >= 0) unpack(file, at, found);
    }),
  );
  if (open && word.length > 1) {
    const first = Math.max(0, place(manifest.words, word));
    for (let f = first; f < Math.min(first + PREFIX_FILES, manifest.words.length); f++) {
      const file = await words(f);
      file.head.forEach(([w], i) => w.startsWith(word) && unpack(file, i, found));
      if (file.head[file.head.length - 1][0] > `${word}\uffff`) break;
    }
  }
  return found;
}

/** Letters to add, drop, change or swap to turn one word into another, counted up to a limit. */
function distance(a: string, b: string, limit: number): number {
  if (Math.abs(a.length - b.length) > limit) return limit + 1;
  let before: number[] = [];
  let row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++) {
      const same = a[i - 1] === b[j - 1];
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (same ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) next[j] = Math.min(next[j], before[j - 2] + 1);
    }
    [before, row] = [row, next];
  }
  return row[b.length];
}

/** Choose up to `cap` word-index files for spelling suggestions, skipping numeric-coded ID buckets (e.g. LCSH `sh00...`/`sh85...`). */
export function pickWordFiles(wordStarts: string[], word: string, cap = 12): number[] {
  if (!wordStarts.length || word.length < 2) return [];
  const stem = word.slice(0, 2);
  const first = Math.max(0, place(wordStarts, stem));
  const last = Math.max(0, place(wordStarts, `${stem}\uffff`));
  // For ASCII two-letter stems, jump past digit-coded identifier buckets like "sh00..." / "sh85...".
  const alphaFirst = /^[a-z]{2}$/.test(stem) ? Math.max(first, place(wordStarts, `${stem}a`)) : first;
  const start = alphaFirst <= last ? alphaFirst : first;
  const total = last - start + 1;
  if (total <= cap) return Array.from({ length: total }, (_, i) => start + i);
  const mid = Math.max(start, Math.min(last, place(wordStarts, word.slice(0, 3))));
  const windowStart = Math.max(start, Math.min(mid - Math.floor(cap / 2), last - cap + 1));
  return Array.from({ length: cap }, (_, i) => windowStart + i);
}

/** The most used word that is spelled almost like this one and starts the same way. */
async function nearest(word: string): Promise<string | null> {
  if (word.length < 4 || /\d/.test(word)) return null;
  let best: [number, number, string] | null = null;
  const files = await Promise.all(pickWordFiles(manifest.words, word).map((i) => words(i)));
  for (const { head } of files) {
    for (const [other, uses] of head) {
      if (/\d/.test(other)) continue;
      const far = distance(word, other, 2);
      if (far && far <= 2 && uses > 2) {
        const score = far * 4 - Math.log2(uses);
        if (!best || score < best[0]) best = [score, uses, other];
      }
    }
  }
  return best?.[2] ?? null;
}

export interface Results {
  /** Records whose name or code is exactly the search. */
  exact: number[];
  all: number[];
  missing: string[];
  suggestion: string | null;
}

export async function search(text: string): Promise<Results> {
  const split = tokens(text);
  if (!split.length) return { exact: [], all: [], missing: [], suggestion: null };
  const cited = (await Promise.all(citation(text).map(hashed))).find((found) => found.length) ?? [];
  const [exact, sets] = await Promise.all([
    hashed(`=${split.join(' ')}`),
    Promise.all(split.map((word, i) => holding(word, i === split.length - 1))),
  ]);
  const [smallest, ...rest] = [...sets].sort((a, b) => a.size - b.size);
  const all = [...smallest].filter((n) => rest.every((set) => set.has(n))).sort((a, b) => a - b);
  const missing = split.filter((_, i) => !sets[i].size);
  let suggestion = null;
  if (missing.length) {
    const fixed = await Promise.all(split.map(async (word) => (missing.includes(word) ? nearest(word) : word)));
    if (fixed.every(Boolean)) suggestion = fixed.join(' ');
  }
  const first = [...new Set([...cited, ...exact])];
  return { exact: first, all: [...first, ...all.filter((n) => !first.includes(n))], missing, suggestion };
}

/** The list that each record is in, by record number. */
export const listsOfAll = async () => new Uint8Array(await bytes('lists'));
export const definitions = () => json<Definition[]>('ids');
export const browse = (slug: string, page: number) => json<Row[]>(`b/${slug}/${page}`);
export const roots = (slug: string) => json<[string, string, string | null, number][]>(`b/${slug}/roots`);

/** ID kinds whose written format accepts the value. An example that matches exactly comes first. */
export async function fits(value: string): Promise<{ definition: Definition; exact: boolean; loose: boolean }[]> {
  const text = value.trim();
  return (await definitions())
    .filter(([, , pattern, examples]) => examples.includes(text) || (pattern && new RegExp(`^(?:${pattern})$`, 'u').test(text)))
    .map((definition) => ({
      definition,
      exact: definition[3].includes(text),
      loose: !definition[2] || new RegExp(`^(?:${definition[2]})$`, 'u').test('Any words at all?'),
    }))
    .sort((a, b) => Number(b.exact) - Number(a.exact));
}

/** An agency that took two sets of functions is listed twice in the event, and named once here. */
export const results = (event: AgencyEvent): Ref[] => [...new Map(event.to.map(([key, name]) => [key, name])).entries()];

/** Every recorded change that led to this record or came from it, oldest first, and the records at the end of the line. */
export async function history(item: Item): Promise<{ events: AgencyEvent[]; latest: Ref[] }> {
  const key = `${manifest.lists[item.l].slug}/${item.k}`;
  const known = new Map<string, Item | null>([[key, item]]);
  const events = new Map<string, AgencyEvent>();
  const latest = new Map<string, Ref>();
  const walk = async (from: string[], onward: boolean) => {
    const seen = new Set(from);
    for (let turn = 0; from.length && turn < 12; turn++) {
      const found = await Promise.all(from.map(async (k) => known.get(k) ?? (known.set(k, await record(k)), known.get(k))));
      const next = new Set<string>();
      found.forEach((one, i) => {
        const steps = (one?.x?.events ?? []).filter((e) => (onward ? e.from : e.to).some(([k]) => k === from[i]));
        for (const step of steps) {
          events.set(JSON.stringify([step.date, step.from, step.to]), step);
          for (const [k] of onward ? step.to : step.from) if (!seen.has(k)) next.add(k);
        }
        if (onward && !steps.length && one) latest.set(from[i], [from[i], one.n]);
      });
      next.forEach((k) => seen.add(k));
      from = [...next];
    }
  };
  await walk([key], true);
  await walk([key], false);
  return { events: [...events.values()].sort((a, b) => a.date.localeCompare(b.date)), latest: [...latest.values()] };
}
