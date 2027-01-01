import { DATA_BASE } from './config.ts';
import { classifyRefSpecRoute, recordColdShardBytes, trackDataPerf } from './telemetry.ts';
import { citation, citationsIn, dice, fold, forms, place as filed, stem, STOP, tokens, withoutCitations, yearOnly } from './text.ts';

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
  /** The change was a rename. In any other, the work went to one or more agencies, some of them older than the change. */
  became?: boolean;
  /** The date is the day that the old agency closed, after its work had moved. */
  closed?: boolean;
  /** The agency that took the work had another name on the day. */
  renamedSince?: boolean;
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
  /** The act that a Code section is part of. The name falls back on the law's number. `within` names the law that the act is one part of. */
  of?: [key: string, name: string, also: string, act: string, within?: string];
  /** The acts that a CFR part's cited Code sections are part of, the most cited first. */
  acts?: [key: string, name: string, also: string, sections: string[], within?: string][];
  /** The ranges of Code sections that a CFR part cites. `whole` means that one act holds all of the range, or none does. */
  ranges?: [first: string, last: string, whole: boolean][];
  /** Whether RefSpec links all that a CFR part cites, or only some of it. Absent when a reader could not tell. */
  linked?: 'all' | 'some' | 'chapters';
  /** Section numbers that a note cites for an older text, which now belong to another law. `moved` says where the text went. */
  former?: [title: string, first: string, last: string | null, then: string | null, moved: string[]][];
  signed?: string; president?: string; cite?: string; closed?: [date: string, scope: string, url: string];
  /** What the Federal Register's own description says about how an agency ended. */
  ended?: string;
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
export const MANIFEST_FILE = 'manifest-3.json';

export let manifest: Manifest;
const numbers = new Map<string, number>();

export async function start() {
  const started = performance.now();
  const route_template = typeof location !== 'undefined' ? classifyRefSpecRoute(location.pathname, location.search).route_template : '';
  let httpStatus = 0;
  try {
    // The name carries the format, so that a page a browser kept from before a change of format stops instead of misreading.
    const response = await fetch(`${DATA_BASE}${MANIFEST_FILE}`, { cache: 'no-cache' });
    httpStatus = response.status ?? 0;
    if (!response.ok) throw new Error(`manifest: ${response.status}`);
    manifest = await response.json();
    numbers.clear();
    held.clear();
    broad.clear();
    manifest.lists.forEach((list, i) => numbers.set(list.slug, i));
    const len = Number(response.headers?.get?.('content-length') ?? 0);
    trackDataPerf({
      surface: 'boot',
      route_template,
      engine_path: 'r2-shard',
      status: 'ok',
      http_status: httpStatus || undefined,
      bytes: Number.isFinite(len) && len > 0 ? len : undefined,
      latency_ms: Math.round(performance.now() - started),
    });
  } catch (err) {
    const name = (err as { name?: unknown } | null)?.name;
    trackDataPerf({
      surface: 'boot',
      route_template,
      engine_path: 'r2-shard',
      status: httpStatus >= 400 ? 'http_error' : typeof name === 'string' && name ? name : 'error',
      http_status: httpStatus || undefined,
      latency_ms: Math.round(performance.now() - started),
    });
    throw err;
  }
}

export const listNumber = (slug: string) => numbers.get(slug) ?? -1;
export const listOf = (key: string) => manifest.lists[listNumber(key.slice(0, key.indexOf('/')))];

const held = new Map<string, Promise<ArrayBuffer>>();

/** One gzip data file. Recent files stay in memory; a failed one is asked for again. */
export function bytes(name: string): Promise<ArrayBuffer> {
  let file = held.get(name);
  if (file) held.delete(name);
  else {
    file = fetch(`${DATA_BASE}${manifest.version}/${name}.bin`).then(async (response) => {
      if (!response.ok || !response.body) throw new Error(`${name}: ${response.status}`);
      const buf = await new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
      recordColdShardBytes(buf.byteLength);
      return buf;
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

const PREFIX_FILES = 3;
const BROAD = 2000;
const TOP = 60;
const PRIMARY = 2, SECONDARY = 1;
interface Posting { all: number[]; field: Record<number, number>; df: number }

function unpack(body: Uint8Array, start: number, end: number, into: Posting, field: number) {
  let value = 0;
  let gap = 0;
  let shift = 0;
  for (let i = start; i < end; i++) {
    gap |= (body[i] & 127) << shift;
    shift += 7;
    if (body[i] < 128) {
      value += gap;
      if (!into.field[value]) {
        into.all[into.df++] = value;
        into.field[value] = field;
      }
      gap = shift = 0;
    }
  }
}

/** Forms are alternatives for one term. Each stream starts its own deltas at zero. */
async function holding(word: string, prefix = false): Promise<Posting> {
  const matches: [Words, number][] = [];
  const spellings = forms(word);
  if (prefix) {
    const first = Math.max(0, place(manifest.words, word));
    for (let f = first; f < Math.min(first + PREFIX_FILES, manifest.words.length); f++) {
      if (f > first && !manifest.words[f].startsWith(word)) break;
      const file = await words(f);
      file.head.forEach(([w], i) => {
        if (w.startsWith(word) && !spellings.includes(w)) matches.push([file, i]);
      });
    }
  } else if (manifest.words.length) {
    const files = await Promise.all(spellings.map((form) => words(Math.max(0, place(manifest.words, form)))));
    files.forEach((file, i) => {
      const at = file.head.findIndex(([w]) => w === spellings[i]);
      if (at >= 0) matches.push([file, at]);
    });
  }
  // Broad postings use a byte per record instead of two large hash sets.
  // Read every primary stream first so a secondary spelling cannot demote a hit.
  const df = matches.reduce((sum, [file, at]) => sum + file.head[at][1], 0);
  const fieldById = df > BROAD ? new Uint8Array(manifest.count) : Object.create(null);
  const result: Posting = { all: new Array(df), field: fieldById, df: 0 };
  for (const field of [PRIMARY, SECONDARY]) {
    for (const [{ head, starts, body }, at] of matches) {
      const middle = starts[at] + head[at][2];
      if (field === PRIMARY) unpack(body, starts[at], middle, result, field);
      else unpack(body, middle, starts[at + 1], result, field);
    }
  }
  result.all.length = result.df; // Singular and plural may identify the same record.
  return result;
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
  const letters = (text: string) => [...text].sort().join('');
  const own = letters(word);
  let best: [number, number, string] | null = null;
  const files = await Promise.all(pickWordFiles(manifest.words, word).map((i) => words(i)));
  for (const { head } of files) {
    for (const [other, uses] of head) {
      if (other.length < 4 || uses <= 2 || /\d/.test(other)) continue;
      const far = distance(word, other, most);
      if (!far || far > most) continue;
      // A swap can break several adjacent letter pairs, especially in a short word.
      const reordered = letters(other) === own;
      if (!reordered && dice(word, other) < 0.55) continue;
      const score = (reordered ? 1 : far) * 4 - Math.log2(uses);
      if (!best || score < best[0]) best = [score, uses, other];
    }
  }
  return best?.[2] ?? null;
}

export interface Results {
  /** Cited records first, then exact names, synonyms and codes. */
  exact: number[];
  all: number[];
  missing: string[];
  /** Spelling used when only a corrected query found records. */
  corrected?: string;
  /** Some results match only part of the query. */
  partial?: boolean;
  /** The last tier can match fewer than 60% of the words. */
  soft?: boolean;
}

// The search page, spelling suggestions and regulation finder can all ask for
// the same word. Bound retained results by record count, and keep caller arrays private.
const broad = new Map<string, Results>();
const MAX_CACHED_HITS = 250_000;
function copyResults(result: Results): Results {
  return { ...result, exact: result.exact.slice(), all: result.all.slice(), missing: result.missing.slice() };
}

interface Cited { numbers: number[]; key?: string; ambiguous?: boolean }

/** Resolve each span independently, trying its most specific address first. */
export async function citedRecords(text: string, single = false, spans = [...citationsIn(text)]): Promise<Cited> {
  if (single || !spans.length) return resolveCitation(text, single);
  const references = new Set(spans.map(([span]) => span));
  const found = await Promise.all([...references].map((span) => resolveCitation(span, false)));
  return found.length === 1 ? found[0] : { numbers: [...new Set(found.flatMap((hit) => hit.numbers))] };
}

async function resolveCitation(text: string, single: boolean): Promise<Cited> {
  const keys = citation(text);
  if (keys[0]?.startsWith('stat/')) {
    const pages = (await import('../statutes.ts')).default;
    const laws = pages[keys[0].slice(5)] ?? [];
    // The reader links a shared page to search, where all its laws can be listed.
    if (single && laws.length > 1) return { numbers: [], ambiguous: true };
    const numbers = (await Promise.all(laws.map(hashed))).flat();
    return { numbers, key: laws.length === 1 && numbers.length ? laws[0] : undefined };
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
    // When a title names both a section and its act, lead with the section.
    const usc = listNumber('usc');
    // The index puts a disputed agency abbreviation among secondary names.
    // Lead with the issuing roster's code, even when a subject has the same alias.
    const agency = listNumber('agency');
    const disputed = rows.some((t, i) => i >= ids.length && t.list === agency && t.code?.toLowerCase() === name);
    const regsgov = listNumber('regsgov');
    const priority = new Map(found.map((n, i) => {
      const t = rows[i];
      const first = t.list === usc || (disputed && t.list === regsgov && t.local.toLowerCase() === name);
      return [n, 2 * Number(!!t.status) + Number(!first)];
    }));
    const activeFirst = (a: number, b: number) => priority.get(a)! - priority.get(b)!;
    ids.sort(activeFirst);
    secondary.sort(activeFirst);
    // Hide a subdivision only when the same heading is present. Its own code still finds it.
    const lcsh = listNumber('lcsh');
    const authorized = new Set(rows.filter((t) => t.list === lcsh && !t.status && t.part !== 'LCSH subdivision').map((t) => t.label));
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

const idf = ({ df }: Posting) => Math.log((manifest.count + 1) / (df + 0.5));
const rareTerm = (term: Posting) => term.df > 0 && idf(term) >= 2.5;

function intersection(terms: Posting[]) {
  if (terms.length === 1) return terms[0].all;
  const [smallest, ...rest] = [...terms].sort((a, b) => a.all.length - b.all.length);
  return smallest.all.filter((n) => rest.every((term) => term.field[n]));
}

function quorum(terms: Posting[], queryLength: number) {
  if (queryLength <= 3 && terms.some((term) => !term.df)) return [];
  const needed = Math.ceil(0.6 * terms.length);
  const rare = terms.filter(rareTerm);
  const minimum = queryLength >= 4 ? 3 : 1;
  if (rare.length < minimum || terms.filter((t) => t.df).length < needed) return [];
  const hits = new Map<number, number>();
  for (const term of rare) for (const n of term.all) hits.set(n, (hits.get(n) ?? 0) + 1);
  const matches = [];
  for (const [n, count] of hits) {
    if (count >= minimum && terms.reduce((total, term) => total + Number(!!term.field[n]), 0) >= needed) matches.push(n);
  }
  return matches;
}

/** Binary field frequencies. Normalize first, then saturate once per query term. */
function bm25f(terms: Posting[], lengths: Uint8Array, minimum = 0) {
  const weights = terms.map(idf);
  const prior = 0.35 * Math.min(1, ...weights);
  return (n: number) => {
    const length = (lengths[n >> 1] >> (4 * (n & 1))) & 15;
    // Cap the length penalty at tf=2. Its saturated weight (1.375) still beats
    // a secondary match (1) plus the entire static prior (at most 0.35).
    const primary = 4 / Math.min(2, 0.4 + 0.6 * length / manifest.avgLength);
    let score = prior * (1 - n / manifest.count);
    let matched = 0;
    for (let i = 0; i < terms.length; i++) {
      const field = terms[i].field[n];
      if (!field) continue;
      matched++;
      const tf = field === PRIMARY ? primary : 1;
      score += weights[i] * (2.2 * tf) / (1.2 + tf);
    }
    if (!minimum) return score;
    return matched >= minimum ? score + matched / terms.length : -Infinity;
  };
}

interface Tier { ids: number[]; terms?: Posting[]; prefix?: boolean }
interface Scored { n: number; score: number }
const byScore = (a: Scored, b: Scored) => b.score - a.score || a.n - b.n;

/** Keep the best 60 through each batch. The rest still count toward list filters and pagination. */
function best(ids: Iterable<number>, score: (n: number) => number) {
  const top: Scored[] = [];
  let cutoff: Scored | undefined;
  for (const n of ids) {
    const value = score(n);
    if (value === -Infinity || (cutoff && (value < cutoff.score || (value === cutoff.score && n > cutoff.n)))) continue;
    top.push({ n, score: value });
    if (top.length === 2 * TOP) {
      top.sort(byScore).length = TOP;
      cutoff = top[TOP - 1];
    }
  }
  return top.sort(byScore).slice(0, TOP);
}

function mergePostings(group: Posting[]): Posting {
  const active = group.filter((term) => term.df > 0);
  if (active.length <= 1) return active[0] ?? group[0];
  const total = active.reduce((sum, term) => sum + term.df, 0);
  const field: Record<number, number> = total > BROAD ? new Uint8Array(manifest.count) : Object.create(null);
  const all: number[] = [];
  for (const term of active) {
    for (const n of term.all) {
      const current = field[n] ?? 0;
      const next = term.field[n];
      if (!current) all.push(n);
      if (next > current) field[n] = next;
    }
  }
  return { all, field, df: all.length };
}

function groupWordFamilies(words: string[], postings: Posting[], minLength = 1): Posting[] {
  const parent = words.map((_, i) => i);
  const find = (i: number): number => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  const owner = new Map<string, number>();
  words.forEach((word, i) => {
    if (word.length < minLength) return;
    for (const form of forms(word)) {
      const seen = owner.get(form);
      if (seen === undefined) owner.set(form, find(i));
      else parent[find(seen)] = find(i);
    }
  });
  const groups = new Map<number, Posting[]>();
  words.forEach((word, i) => {
    if (word.length < minLength) return;
    const root = find(i);
    const group = groups.get(root);
    if (group) group.push(postings[i]);
    else groups.set(root, [postings[i]]);
  });
  return [...groups.values()].map(mergePostings);
}

/** Walk up to six loaded lists. Score each record once without storing their union. */
async function softMatches(words: string[], postings: Posting[]) {
  // An isolated digit in a code and spellings whose forms() sets overlap are not independent evidence.
  const terms = groupWordFamilies(words, postings, 2);
  const known = terms.filter((term) => term.df > 0);
  if (known.length < 2) return [];
  const seeds = known.filter(rareTerm).sort((a, b) => a.df - b.df).slice(0, 6);
  // Missing words still count toward coverage, but rule out a lone rare seed.
  const hasMissing = terms.some((term) => !term.df) || words.some((word, i) => word.length < 2 && !postings[i].df);
  if (!seeds.length || (seeds.length === 1 && hasMissing)) return [];
  const minimum = seeds.length === 1 && idf(seeds[0]) >= 5 ? 1 : 2;
  if (minimum === postings.length) return []; // The strict intersection already has every such hit.
  function* candidates() {
    for (const [i, seed] of seeds.entries()) {
      const earlier = seeds.slice(0, i);
      for (const n of seed.all) if (!earlier.some((term) => term.field[n])) yield n;
    }
  }
  const score = bm25f(terms, new Uint8Array(await bytes('len')), minimum);
  return best(candidates(), score).map(({ n }) => n);
}

/** Preserve the order of exact aliases. Rank only within each remaining tier. */
async function rank(tiers: Tier[], split: string[]) {
  let remaining = TOP;
  const results = await Promise.all(tiers.map(async ({ ids, terms, prefix }) => {
    if (!terms) return ids;
    const limit = Math.min(remaining, ids.length);
    remaining -= limit;
    if (ids.length < 2) return ids;
    const score = bm25f(terms, new Uint8Array(await bytes('len')));
    const ranked = ids.length > BROAD ? best(ids, score) : ids.map((n) => ({ n, score: score(n) })).sort(byScore);
    if (split.length > 1 && limit > 1) {
      // A phrase in the displayed title beats the same words scattered across synonyms.
      const pairs = split.slice(1).map((word, i) => ` ${split[i]} ${word}${prefix && i === split.length - 2 ? '' : ' '}`);
      const bonus = 0.3 * terms.reduce((sum, term) => sum + idf(term), 0) / terms.length;
      const top = ranked.slice(0, limit);
      const rows = await titles(top.map(({ n }) => n));
      rows.forEach(({ label }, i) => {
        const title = ` ${tokens(label).join(' ')} `;
        top[i].score += bonus * pairs.filter((pair) => title.includes(pair)).length / pairs.length;
      });
      top.sort(byScore);
      ranked.splice(0, limit, ...top);
    }
    if (ranked.length === ids.length) return ranked.map(({ n }) => n);
    const selected = new Set(ranked.map(({ n }) => n));
    // Compact the tail in place, preserving posting order after the ranked page.
    let at = ids.length;
    for (let i = ids.length - 1; i >= 0; i--) if (!selected.has(ids[i])) ids[--at] = ids[i];
    ranked.forEach(({ n }, i) => { ids[i] = n; });
    return ids;
  }));
  return results.length === 1 ? results[0] : results.flat();
}

export async function search(text: string): Promise<Results> {
  const cached = broad.get(text);
  if (cached) return copyResults(cached);
  const index = manifest;
  const spans = [...citationsIn(text)];
  // Keep the full name for exact lookup. Expand "Sec." before tokenization loses its dot.
  const words = (s: string) => tokens(s.replace(/^\s*[Ss]ec\.\s+(?=\d)/, 'section '));
  const residual = withoutCitations(text, spans);
  const name = words(text);
  // A standalone word like “OR” can be a code. Only strip stop words in phrases.
  let split = (residual === text ? name : words(residual)).filter((word) => name.length === 1 || !STOP.has(word));
  let preCited: Awaited<ReturnType<typeof citedRecords>> | undefined;
  if (!split.length || yearOnly(text)) {
    preCited = await citedRecords(text, false, spans);
    const fallback = residual !== text && !spans.length && !yearOnly(text)
      ? name.filter((word) => name.length === 1 || !STOP.has(word))
      : [];
    if (preCited.numbers.length || !fallback.length) {
      return { exact: preCited.numbers, all: preCited.numbers.slice(), missing: [] };
    }
    // A standalone NNNN-NNNN string (e.g. 1939-1945 or ISSN) that misses omb-form/ falls back to lexical tokens.
    split = fallback;
  }
  const distinct = [...new Set(split)];
  const [cited, names, terms] = await Promise.all([
    preCited ? Promise.resolve(preCited) : citedRecords(text, false, spans),
    exactNames(name),
    Promise.all(distinct.map((word) => holding(word))),
  ]);
  const exact = [...new Set([...cited.numbers, ...names.ids.filter((n) => !names.hidden.has(n))])];
  const seen = new Set([...exact, ...names.hidden]);
  const tiers: Tier[] = [];
  let count = exact.length;
  function add(ids: number[], terms?: Posting[], prefix = false) {
    if (!ids.length) return;
    // Only build a duplicate filter for a tier if another tier follows it.
    for (const n of tiers.at(-1)?.ids ?? []) seen.add(n);
    let size = 0;
    for (const n of ids) if (!seen.has(n)) ids[size++] = n;
    ids.length = size;
    if (size) tiers.push({ ids, terms, prefix });
    count += size;
  }
  const matches = intersection(terms);
  // A complete primary match beats a component or a rider of another law.
  if (names.secondary.length) {
    add(matches.filter((n) => terms.every((term) => term.field[n] === PRIMARY)), terms);
    add(names.secondary);
  }
  add(matches, terms);
  const last = split.at(-1)!;
  const missing = distinct.filter((_, i) => !terms[i].df);
  const lastIdx = distinct.indexOf(last);
  if (count < 25 && last.length >= 3 && terms.every((t, i) => i === lastIdx || t.df > 0)) {
    const prefix = await holding(last, true);
    const expanded = terms.with(lastIdx, prefix);
    add(intersection(expanded), expanded, true);
    if (prefix.df && missing.includes(last)) missing.splice(missing.indexOf(last), 1);
  }
  const flags: Pick<Results, 'partial' | 'soft' | 'corrected'> = {};
  if (count < 10 && terms.length >= 2) {
    const before = count;
    const grouped = groupWordFamilies(distinct, terms);
    if (grouped.length >= 3) add(quorum(grouped, grouped.length), grouped);
    // Keep the short-query spelling guard. One unknown word can change the whole question.
    if (count < 10 && (terms.length >= 4 || terms.every((term) => term.df))) {
      const strong = count;
      add(await softMatches(distinct, terms));
      if (count > strong) flags.soft = true;
    }
    if (count > before) flags.partial = true;
  }
  if (!count && missing.length) {
    const fixed = await Promise.all(distinct.map((word, i) => terms[i].df ? word : nearest(word)));
    if (fixed.every((word) => word !== null) && new Set(fixed.map(fold)).size === distinct.length) {
      const corrected = await Promise.all(fixed.map((word, i) => word === distinct[i] ? terms[i] : holding(word)));
      add(intersection(corrected), corrected);
      if (count) {
        const replacements = new Map(distinct.map((word, i) => [word, fixed[i]]));
        flags.corrected = split.map((word) => replacements.get(word)).join(' ');
      }
    }
  }
  const result = { exact, all: exact.concat(await rank(tiers, split)), missing, ...flags };
  if (index === manifest && split.length === 1 && count > BROAD && count <= MAX_CACHED_HITS) {
    broad.set(text, copyResults(result));
    let total = 0;
    for (const [key, entry] of [...broad].reverse()) {
      total += entry.all.length;
      if (total > MAX_CACHED_HITS) broad.delete(key);
    }
  }
  return result;
}

/** Whether any record in English says this word. A longer word that starts with it does not count. */
export async function known(word: string) {
  const [{ all }, lists] = await Promise.all([holding(word), listsOfAll()]);
  for (const n of all) if (!abroad(lists[n])) return true;
  return false;
}
const FOREIGN = new Set(['ndl', 'ndl-name', 'gnd', 'rameau', 'bne', 'bncf', 'yso', 'umthes']);
export const abroad = (list: number) => FOREIGN.has(manifest.lists[list].slug);

/** The most used word with the same stem, other than its own plural: "eviction" for "evicted". */
export async function related(word: string): Promise<string | null> {
  const root = stem(word);
  if (!root) return null;
  let best: [string, number] | null = null;
  const first = Math.max(0, place(manifest.words, root));
  for (let f = first; f < Math.min(first + PREFIX_FILES, manifest.words.length); f++) {
    for (const [other, uses] of (await words(f)).head) if (fold(other) !== fold(word) && stem(other) === root && (!best || uses > best[1])) best = [other, uses];
  }
  return best?.[0] ?? null;
}

/** The list that each record is in, by record number. */
export const listsOfAll = async () => new Uint8Array(await bytes('lists'));
export const definitions = () => json<Definition[]>('ids');
export const browse = (slug: string, page: number) => json<Row[]>(`b/${slug}/${page}`);
export const roots = (slug: string) => json<[string, string, string | null, number][]>(`b/${slug}/roots`);

/** A format that accepts a sentence, or any plain word, says nothing about a code. */
const PLAIN_TEXT = ['Any words at all?', 'popcorn', 'word'];

/** ID kinds whose written format accepts the value. An example that matches exactly comes first. */
export async function fits(value: string): Promise<{ definition: Definition; exact: boolean; loose: boolean }[]> {
  const text = value.trim();
  return (await definitions())
    .filter(([, , pattern, examples]) => examples.includes(text) || (pattern && new RegExp(`^(?:${pattern})$`, 'u').test(text)))
    .map((definition) => ({
      definition,
      exact: definition[3].includes(text),
      loose: !definition[2] || PLAIN_TEXT.some((words) => new RegExp(`^(?:${definition[2]})$`, 'u').test(words)),
    }))
    .sort((a, b) => Number(b.exact) - Number(a.exact));
}

/** Whether an agency has ended, by the Federal Register's record of it. Its regulations can outlast it in the Code. */
export async function hasEnded(item: Item): Promise<boolean> {
  const slug = manifest.lists[item.l].slug;
  if (slug === 'agency') return Boolean(item.s);
  if (slug !== 'ecfr-agency') return false;
  const same = (item.e ?? []).filter(([group]) => group === 'same').flatMap(([, , found]) => found).find(([list]) => manifest.lists[list].slug === 'agency');
  return Boolean(same && (await record(`agency/${same[1]}`))?.s);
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
