import { citation, dice, fold, forms, place as filed, stem, tokens, yearOnly } from './text.ts';

export type Group =
  | 'use' | 'usedfor' | 'parent' | 'children' | 'same' | 'close' | 'wider' | 'tighter' | 'nearby' | 'group'
  | 'broader' | 'narrower' | 'related' | 'members' | 'subjects' | 'regulations' | 'cfrtitles' | 'writers'
  | 'accounts' | 'holders' | 'authority' | 'allows' | 'spans' | 'spanned' | 'cites' | 'citedby' | 'writes' | 'writtenby'
  | 'runby' | 'forms' | 'changed' | 'changedby' | 'ended' | 'endedby' | 'restored' | 'restoredby';

export interface List {
  slug: string; collection: string; rights: string; publisher: string; name: string; about: string;
  source: string; date: string; count: number; pages: string[]; roots: number; parts: number; defined: number;
  best: [local: string, label: string, code: string | null][];
}
export type Source = [kind: 'stated' | 'review' | 'rule', text: string, date: string];
export interface Manifest {
  format: number; avgLength: number;
  version: string; atlas: string; release: string; count: number; links: number; names: number;
  firsts: number[]; words: string[]; lists: List[]; sources: Source[]; between: [number, number, number][];
  ties: string;
  ideas: { at: string; count: number; perFile: number; keyFiles: number; foreignKeyFiles?: number; graph?: string };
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
export type LawName = [name: string, places: [string, string][], cite?: [volume: number, page: number] | null];
export type AgencyName = [name: string, relation: 'same' | 'partOf' | null, reasoning: string, citations: [label: string, url: string][]];
export type SectionName = [name: string, law: string];
export interface Extra {
  fr?: number; events?: AgencyEvent[]; names?: (LawName | AgencyName | SectionName)[]; no?: [string, string][]; codes?: [string, string][];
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
  /** The act that a Code section is part of. The name falls back on the law's number. */
  of?: [key: string, name: string, also: string, act: string];
  /** The acts that a CFR part's cited Code sections are part of, the most cited first. */
  acts?: [key: string, name: string, also: string, sections: string[]][];
  signed?: string; president?: string; cite?: string; closed?: [date: string, scope: string, url: string];
  /** The laws that an agency's rules cite most, each with the number of its parts that cite it. */
  behind?: [key: string, label: string, parts: number][];
  requests?: [reference: string, status: string | null, concluded: string | null, expires: string | null][]; in2001?: boolean;
  /** The office a form's agency code names, when the Federal Register lists only the department around it. */
  office?: string;
  urls?: [title: string, url: string][]; urlsSource?: [publisher: string, date: string]; urlsTotal?: number;
  pastApprovalDate?: boolean;
  samAccounts?: string[];
}
export interface Item {
  l: number; k: string; n: string; c?: string; p?: string; d?: string; o?: string[]; s?: string; g?: string; u?: string;
  a?: [string, string?][]; m?: string[]; e?: [Group, number[], Neighbor[]][]; x?: Extra;
}
/** The third value is a reviewer's explanation on an agency, a Stat. page on a law. */
export function namesFor(slug: string, names: Extra['names'] = []) {
  return {
    agency: slug === 'agency' ? names.filter((row): row is AgencyName => row.length === 4) : [],
    section: slug === 'usc' ? names.filter((row): row is SectionName => row.length === 2 && typeof row[1] === 'string') : [],
    laws: slug === 'law' ? names.filter((row): row is LawName => Array.isArray(row[1])) : [],
  };
}

/** A bridged account may be flagged on the agency or in the source for its links. */
export function samBridge(item: Item) {
  const accounts = new Set(item.x?.samAccounts);
  return (group: Group, sources: Source[], local: string) =>
    (group === 'accounts' || group === 'holders') && (sources.some(([, text]) => text.includes('via SAM.gov')) ||
      (group === 'accounts' && (accounts.has(local) || accounts.has(`treasury-account/${local}`))));
}

export type Definition = [local: string, label: string, pattern: string | null, examples: string[]];
export type Row = [local: string, label: string, code: string | null, part: string | null, links: number];

export const CACHE_SIZE = 400;
const NAMES_PER_FILE = 256;
const KEY_FILES = 2048;
const BASE = '/data/';

export let manifest: Manifest;
const numbers = new Map<string, number>();

export async function start() {
  // The name carries the format, so that a page a browser kept from before a change of format stops instead of misreading.
  const response = await fetch(`${BASE}manifest-3.json`, { cache: 'no-cache' });
  if (!response.ok) throw new Error(`manifest: ${response.status}`);
  manifest = await response.json();
  numbers.clear();
  held.clear();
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
  if (held.size > CACHE_SIZE) held.delete(held.keys().next().value!);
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

interface Words { head: [word: string, df: number, primaryBytes: number, secondaryBytes?: number][]; starts: number[]; body: Uint8Array }
const wordFiles = new WeakMap<ArrayBuffer, Words>();

async function words(file: number): Promise<Words> {
  const buffer = await bytes(`w/${file}`);
  let found = wordFiles.get(buffer);
  if (!found) {
    const size = new DataView(buffer).getUint32(0, true);
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
    const starts = [0];
    for (const [, , primary, secondary = 0] of head) starts.push(starts.at(-1)! + primary + secondary);
    wordFiles.set(buffer, (found = { head, starts, body: new Uint8Array(buffer, 4 + size) }));
  }
  return found;
}

function unpack(body: Uint8Array, start: number, end: number, into: Set<number>) {
  let value = 0;
  let gap = 0;
  let shift = 0;
  for (let i = start; i < end; i++) {
    gap |= (body[i] & 127) << shift;
    shift += 7;
    if (body[i] < 128) {
      into.add((value += gap));
      gap = shift = 0;
    }
  }
}

const PREFIX_FILES = 3;

interface Posting { primary: Set<number>; all: Set<number>; df: number }

/** Forms are alternatives for one term. Each stream starts its own deltas at zero. */
async function holding(word: string, prefix = false): Promise<Posting> {
  const primary = new Set<number>(), all = new Set<number>();
  let df = 0, matchedForms = 0;
  function include({ head, starts, body }: Words, at: number) {
    const middle = starts[at] + head[at][2];
    unpack(body, starts[at], middle, primary);
    unpack(body, middle, starts[at + 1], all);
    df = head[at][1];
    matchedForms++;
  }
  const spellings = forms(word);
  if (prefix) {
    const first = Math.max(0, place(manifest.words, word));
    for (let f = first; f < Math.min(first + PREFIX_FILES, manifest.words.length); f++) {
      if (f > first && !manifest.words[f].startsWith(word)) break;
      const file = await words(f);
      file.head.forEach(([w], i) => {
        if (w.startsWith(word) && !spellings.includes(w)) include(file, i);
      });
    }
  } else if (manifest.words.length) {
    await Promise.all(spellings.map(async (form) => {
      const file = await words(Math.max(0, place(manifest.words, form)));
      const at = file.head.findIndex(([w]) => w === form);
      if (at >= 0) include(file, at);
    }));
  }
  for (const n of primary) all.add(n);
  // The same record may contain both singular and plural forms.
  return { primary, all, df: matchedForms > 1 ? all.size : df };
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
export async function nearest(word: string): Promise<string | null> {
  if (word.length < 4 || /\d/.test(word)) return null;
  // Two letters off is another word when the word is short: "evict" is not "event".
  const most = word.length > 6 ? 2 : 1;
  let best: [number, number, string] | null = null;
  const files = await Promise.all(pickWordFiles(manifest.words, word).map((i) => words(i)));
  for (const { head } of files) {
    for (const [other, uses] of head) {
      if (other.length < 4 || uses <= 2 || /\d/.test(other)) continue;
      const far = distance(word, other, most);
      if (far && far <= most && dice(word, other) >= 0.55) {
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
}

/** Resolve only citations that exist in this release. A shared first page can name several laws. */
export async function citedRecords(text: string, single = false): Promise<{ numbers: number[]; key?: string; ambiguous?: boolean }> {
  const keys = citation(text);
  if (keys[0]?.startsWith('stat/')) {
    const pages = (await import('../statutes.ts')).default;
    const laws = pages[keys[0].slice(5)] ?? [];
    // The reader links a shared page to search, where all its laws can be listed.
    if (single && laws.length > 1) return { numbers: [], ambiguous: true };
    const numbers = (await Promise.all(laws.map(hashed))).flat();
    return { numbers, key: laws.length === 1 && numbers.length ? laws[0] : undefined };
  }
  // A popular title can identify both a Code section and its act. Ordinary
  // citation variants (ranges and letter suffixes) remain first-existing only.
  if (!single && keys[0]?.startsWith('usc/') && keys[1]?.startsWith('law/')) {
    const hits = await Promise.all(keys.map(hashed));
    return { numbers: hits.flat(), key: keys[hits.findIndex((ids) => ids.length)] };
  }
  for (const key of keys) {
    const numbers = await hashed(key);
    if (numbers.length) return { numbers, key };
  }
  return { numbers: [] };
}

async function exactNames(split: string[]) {
  const name = split.join(' ');
  const primary = await hashed(`=${name}`);
  const variants = new Set<string>();
  if (!primary.length || split.length === 1) {
    variants.add(fold(name));
    for (const word of forms(split.at(-1)!)) variants.add([...split.slice(0, -1), word].join(' '));
    variants.delete(name);
  }
  const [more, aliases] = await Promise.all([
    Promise.all([...variants].map((v) => hashed(`=${v}`))),
    Promise.all([name, ...variants].map((v) => hashed(`~${v}`))),
  ]);
  const ids = [...new Set([...primary, ...more.flat()])];
  const secondary = [...new Set(aliases.flat())];
  const hidden = new Set<number>();
  if (ids.length + secondary.length > 1) {
    const found = [...ids, ...secondary];
    const rows = await titles(found);
    const retired = new Set(found.filter((_, i) => rows[i].status));
    const activeFirst = (a: number, b: number) => Number(retired.has(a)) - Number(retired.has(b));
    ids.sort(activeFirst);
    secondary.sort(activeFirst);
    // Hide a subdivision only when the same heading is present. Its own code still finds it.
    const lcsh = listNumber('lcsh');
    const authorized = new Set(rows.filter((t) => t.list === lcsh && t.part !== 'LCSH subdivision').map((t) => t.label));
    rows.forEach((t, i) => {
      if (t.list === lcsh && t.part === 'LCSH subdivision' && authorized.has(t.label)) hidden.add(found[i]);
    });
  }
  return { ids, secondary, hidden };
}

/** Check only the small live page against the static address index, even for very broad searches. */
export async function additionalHits<T extends { key: string }>(live: T[], numbers: number[]) {
  if (!live.length) return [];
  const hits = new Set(numbers);
  const duplicate = await Promise.all(live.map(async ({ key }) => (await hashed(key)).some((n) => hits.has(n))));
  return live.filter((_, i) => !duplicate[i]);
}

const STOP = new Set(('a an and are as at be by can do does for from how i in is it my of on or our that the their this to '
  + 'was were what when where which who why will with would you your').split(' '));
const idf = ({ df }: Posting) => Math.log((manifest.count + 1) / (df + 0.5));

function intersection(terms: Posting[]) {
  const [smallest, ...rest] = [...terms].sort((a, b) => a.all.size - b.all.size);
  return [...smallest.all].filter((n) => rest.every((term) => term.all.has(n)));
}

function quorum(terms: Posting[]) {
  const needed = Math.ceil(0.6 * terms.length);
  if (terms.filter((t) => t.df).length < needed) return [];
  // Only records in a sufficiently rare posting can meet the IDF floor.
  const candidates = new Set<number>();
  for (const term of terms) if (idf(term) >= 2.5) for (const n of term.all) candidates.add(n);
  return [...candidates].filter((n) => terms.reduce((hits, term) => hits + Number(term.all.has(n)), 0) >= needed);
}

/** Binary field frequencies. Normalize first, then saturate once per query term. */
function bm25f(terms: Posting[], lengths: Uint8Array) {
  const weights = terms.map(idf);
  return (n: number) => {
    const length = (lengths[n >> 1] >> (4 * (n & 1))) & 15;
    const ratio = length / manifest.avgLength;
    const primary = 4 / (0.4 + 0.6 * ratio);
    const secondary = 1.5 / (0.5 + 0.5 * ratio);
    let score = 0.35 * (1 - n / manifest.count);
    for (const [i, term] of terms.entries()) {
      if (!term.all.has(n)) continue;
      const tf = term.primary.has(n) ? primary : secondary;
      score += weights[i] * (2.2 * tf) / (1.2 + tf);
    }
    return score;
  };
}

interface Tier { ids: number[]; terms?: Posting[] }

/** Preserve the order of exact aliases. Rank only within each remaining tier. */
async function rank(tiers: Tier[], split: string[]) {
  const pairs = split.slice(1).map((word, i) => ` ${split[i]} ${word} `);
  let remaining = 60;
  const results = await Promise.all(tiers.map(async ({ ids, terms }) => {
    if (!terms) return ids;
    const limit = Math.min(remaining, ids.length);
    remaining -= limit;
    if (ids.length < 2) return ids;
    const score = bm25f(terms, new Uint8Array(await bytes('len')));
    const ranked = ids.map((n) => ({ n, score: score(n) })).sort((a, b) => b.score - a.score || a.n - b.n);
    if (pairs.length && limit > 1) {
      const top = ranked.slice(0, limit);
      const rows = await titles(top.map(({ n }) => n));
      rows.forEach(({ label }, i) => {
        const title = ` ${tokens(label).join(' ')} `;
        top[i].score += 0.3 * pairs.filter((pair) => title.includes(pair)).length / pairs.length;
      });
      top.sort((a, b) => b.score - a.score || a.n - b.n);
      ranked.splice(0, limit, ...top);
    }
    return ranked.map(({ n }) => n);
  }));
  return results.flat();
}

export async function search(text: string): Promise<Results> {
  const split = tokens(text);
  if (!split.length || yearOnly(text)) return { exact: [], all: [], missing: [] };
  const distinct = [...new Set(split)];
  const [cited, names, terms] = await Promise.all([
    citedRecords(text), exactNames(split), Promise.all(distinct.map((word) => holding(word))),
  ]);
  const exact = [...new Set([...cited.numbers, ...names.ids.filter((n) => !names.hidden.has(n))])];
  const seen = new Set([...exact, ...names.hidden]);
  const tiers: Tier[] = [];
  function add(ids: number[], terms?: Posting[]) {
    const fresh = ids.filter((n) => !seen.has(n));
    for (const n of fresh) seen.add(n);
    if (fresh.length) tiers.push({ ids: fresh, terms });
  }
  const count = () => seen.size - names.hidden.size;
  const matches = intersection(terms);
  // A complete primary match beats an alias. Exact-only aliases include titles of riders.
  if (names.secondary.length) {
    add(matches.filter((n) => terms.every((term) => term.primary.has(n))), terms);
    add(names.secondary);
  }
  add(matches, terms);
  const last = split.at(-1)!;
  const missing = distinct.filter((_, i) => !terms[i].df);
  if (count() < 25 && last.length >= 3) {
    const prefix = await holding(last, true);
    const expanded = terms.with(distinct.indexOf(last), prefix);
    add(intersection(expanded), expanded);
    if (prefix.df && missing.includes(last)) missing.splice(missing.indexOf(last), 1);
  }
  const content = terms.filter((_, i) => !STOP.has(distinct[i]));
  if (count() < 10 && content.length >= 3) add(quorum(content), content);
  if (!count() && missing.length) {
    const fixed = await Promise.all(distinct.map((word, i) => terms[i].df ? word : nearest(word)));
    if (fixed.every((word) => word !== null) && new Set(fixed.map(fold)).size === distinct.length) {
      const corrected = await Promise.all(fixed.map((word, i) => word === distinct[i] ? terms[i] : holding(word)));
      add(intersection(corrected), corrected);
    }
  }
  return { exact, all: [...exact, ...await rank(tiers, split)], missing };
}

/** Whether any record in English says this word. A longer word that starts with it does not count. */
export async function known(word: string) {
  const [{ all }, lists] = await Promise.all([holding(word), listsOfAll()]);
  return [...all].some((n) => !abroad(lists[n]));
}
const FOREIGN = new Set(['ndl', 'ndl-name', 'gnd', 'rameau', 'bne', 'bncf', 'yso', 'umthes']);
export const abroad = (list: number) => FOREIGN.has(manifest.lists[list].slug);

/** The most used word with the same stem: "eviction" for "evicted". */
export async function related(word: string): Promise<string | null> {
  const root = stem(word);
  if (!root) return null;
  let best: [string, number] | null = null;
  const first = Math.max(0, place(manifest.words, root));
  for (let f = first; f < Math.min(first + PREFIX_FILES, manifest.words.length); f++) {
    for (const [other, uses] of (await words(f)).head) if (other !== word && stem(other) === root && (!best || uses > best[1])) best = [other, uses];
  }
  return best?.[0] ?? null;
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
