import { bytes, json, listsOfAll, manifest, record, search, titles, under, type Item, type List, type Ref } from './data.ts';
import { parseIdeasCsr, type IdeasGraph } from './fastGraph.ts';
import { citationsIn, fold, forms, place, tokens } from './text.ts';

/** How a record came to belong to an idea: the heading it starts from, a match, or only its words. */
export type How = '' | 'same' | 'close' | 'words' | 'derived_2hop';
export type Member = [list: number, local: string, name: string, how: How];
export type Near = [key: string, name: string, via?: string];
export type Topic = [key: string, name: string, rules: number, see?: 1];
/** A direct narrower idea with regulations under a starting topic or a same-concept match, and its full count. */
export type Lead = [key: string, name: string, count: number, dir: 'v'];
/** One thing that several lists name. data/ideas.py groups them. */
export interface Idea {
  k: string; n: string; m: Member[];
  /** Publisher status of the heading this idea starts from. */
  st?: string;
  /** Other primary headings with the same folded name, active first. Zero and '' mean no rules or status. */
  also?: [key: string, name: string, rules?: number, status?: string][];
  /** Its definition, and the list that gives it. */
  d?: [text: string, list: number, label?: string];
  /** The wider terms that each list files it under. */
  f?: [list: number, terms: string[], how?: 'words'][];
  /** How many regulations are filed under it. */
  r?: number;
  w?: Near[]; v?: Near[]; s?: Near[];
  /** Federal Register topics that its regulations are filed under. With `see`, the Register's thesaurus sends this name there. */
  t?: Topic[];
  /** Without any, others to try. data/ideas.py finds them. */
  o?: Topic[];
  /** Regulations whose title has one of its names, and that name. */
  p?: [part: string, title: string, code: string, name: string][];
  /** Up to five direct narrower ideas with regulations, ranked by count. Their counts belong to those ideas. */
  nr?: Lead[];
}

const file = (name: string | number) => `${manifest.ideas.at}/${name}`;

async function numberOf(text: string): Promise<number | undefined> {
  const at = place(text);
  const foreign = text.startsWith('~') && manifest.ideas.foreignKeyFiles;
  const shard = at[0] % (foreign || manifest.ideas.keyFiles);
  return under(at, await bytes(file(`${foreign ? 'kf' : 'k'}/${shard}`)))[0];
}

let graphFile: { name: string; pending: Promise<IdeasGraph>; indices: Map<string, number> } | undefined;
const distances = new Map<number, Int16Array>();

/** A missing declaration is a valid older snapshot. A failed download can be retried. */
export function ideaGraph(): Promise<IdeasGraph | null> {
  const { graph } = manifest.ideas;
  if (!graph) return Promise.resolve(null);
  const name = file(graph);
  if (graphFile?.name !== name) {
    distances.clear();
    const indices = new Map<string, number>();
    const pending = bytes(name).then((buffer) => {
      const parsed = parseIdeasCsr(buffer);
      if (parsed.numNodes !== manifest.ideas.count) throw new Error('Idea graph and manifest disagree');
      parsed.keys.forEach((key, i) => indices.set(key, i));
      return parsed;
    });
    graphFile = { name, pending, indices };
    pending.catch(() => { if (graphFile?.pending === pending) graphFile = undefined; });
  }
  return graphFile.pending;
}

/** Before free play loads the graph, use the same address index as the Idea page. */
export async function ideaIndexOf(key: string): Promise<number | undefined> {
  const { graph } = manifest.ideas;
  if (graph && graphFile?.name === file(graph) && graphFile.indices.size) return graphFile.indices.get(key);
  return numberOf(key);
}

export async function solveIdeaPath(fromKey: string, toKey: string, opts?: { allowDerived?: boolean }): Promise<Near[] | null> {
  const graph = await ideaGraph();
  if (!graph) return null;
  const [from, to] = await Promise.all([ideaIndexOf(fromKey), ideaIndexOf(toKey)]);
  if (from === undefined || to === undefined || graph.keys[from] !== fromKey || graph.keys[to] !== toKey) return null;
  // Free play covers the entire component, including paths beyond the default 12 hops.
  const path = graph.shortestPath(from, to, { ...opts, maxHops: graph.numNodes });
  if (!path) return null;
  return Promise.all(path.map(async ({ index, key, via }): Promise<Near> => {
    const { k, n } = await ideaAt(index);
    if (k !== key) throw new Error('Idea graph and records disagree');
    return via ? [k, n, via] : [k, n];
  }));
}

/** One reverse search per goal. Keep a few recent games, never an all-pairs table. */
export async function goalDistances(goalKey: string): Promise<Int16Array | null> {
  const graph = await ideaGraph();
  if (!graph) return null;
  const goal = await ideaIndexOf(goalKey);
  if (goal === undefined || graph.keys[goal] !== goalKey) return null;
  const cached = distances.get(goal);
  if (cached) return cached;
  const hops = graph.distancesTo(goal);
  if (distances.size >= 8) distances.delete(distances.keys().next().value!);
  distances.set(goal, hops);
  return hops;
}

const blocks = new WeakMap<ArrayBuffer, Idea[]>();

export async function ideaAt(n: number): Promise<Idea> {
  const { perFile } = manifest.ideas;
  const buffer = await bytes(file(Math.floor(n / perFile)));
  let block = blocks.get(buffer);
  if (!block) {
    block = JSON.parse(new TextDecoder().decode(buffer)) as Idea[];
    blocks.set(buffer, block);
  }
  return block[n % perFile];
}

export async function ideaOf(key: string): Promise<Idea | null> {
  const n = await ideaIndexOf(key);
  const idea = n === undefined ? null : await ideaAt(n);
  return idea?.k === key ? idea : null;
}

// Ignore case and spacing, but keep distinctions like Art/Arts and Truth-in-lending/Truth in lending.
const spelling = (text: string) => text.trim().toLowerCase().replace(/\s+/g, ' ');

/** Keep the language of the matched name separate from the Idea itself. */
export async function ideaNamed(text: string): Promise<(Idea & { foreign?: string }) | null> {
  const name = fold(text);
  if (!name) return null;
  const english = await numberOf(`=${name}`);
  if (english !== undefined) {
    const idea = await ideaAt(english);
    if (!idea.also?.length) return idea;
    const raw = spelling(text);
    if (raw === spelling(idea.n)) return idea;
    const sibling = idea.also.find(([, label]) => spelling(label) === raw);
    return sibling ? ideaOf(sibling[0]) : idea;
  }
  // The shared fold removes just the s from e.g. "volcanoes".
  const words = tokens(text);
  const last = words.pop()!;
  for (const variant of forms(last).slice(1)) {
    const other = fold([...words, variant].join(' '));
    if (other === name) continue;
    const n = await numberOf(`=${other}`);
    if (n !== undefined) return ideaAt(n);
  }
  const second = await secondIdea(text);
  if (second) return second;
  const n = await numberOf(`~${name}`);
  if (n === undefined) return null;
  const idea = await ideaAt(n);
  const member = idea.m.find((m) => listOfMember(m).collection === 'world' && fold(m[2]) === name);
  return { ...idea, foreign: member ? listOfMember(member).slug : 'world' };
}

/** A thing with regulations that a name can also mean, when its first meaning has none. */
export async function secondIdea(text: string): Promise<Idea | null> {
  const n = await numberOf(`?${fold(text)}`);
  return n === undefined ? null : ideaAt(n);
}

const headings = new WeakMap<IdeasGraph, string[]>();

/** Prefer exact names (including aliases), then heading prefixes and other words in the heading. */
export async function ideaSuggest(text: string): Promise<Near[]> {
  const term = spelling(text);
  if (term.length < 2) return [];
  const [graph, exact] = await Promise.all([ideaGraph(), ideaNamed(text)]);
  const found = new Map<string, string>();
  if (exact) found.set(exact.k, exact.n);
  if (graph) {
    let names = headings.get(graph);
    if (!names) headings.set(graph, names = graph.names.map(spelling));
    for (const prefix of [true, false]) {
      for (let i = 0; i < names.length && found.size < 8; i++) {
        if (prefix ? names[i].startsWith(term) : names[i].includes(' ' + term)) found.set(graph.keys[i], graph.names[i]);
      }
    }
  }
  // Expand uncommon terms through the record index, bounding both title and key reads.
  if (!found.size) {
    const [{ all }, lists] = await Promise.all([search(text), listsOfAll()]);
    const candidates: number[] = [];
    for (const n of all) {
      if (['lcsh', 'fr-topic'].includes(manifest.lists[lists[n]].slug)) candidates.push(n);
      if (candidates.length === 12) break;
    }
    const rows = await titles(candidates);
    const matches = await Promise.all(rows.map(({ list, local }) => ideaOf(`${manifest.lists[list].slug}/${local}`)));
    for (const idea of matches) if (idea && found.size < 8) found.set(idea.k, idea.n);
  }
  return [...found];
}

/** Every English name at once, for reading a whole text. About a megabyte. */
export async function englishNames(): Promise<(folded: string) => number | undefined> {
  const files = await Promise.all(Array.from({ length: manifest.ideas.keyFiles }, (_, n) => bytes(file(`k/${n}`))));
  return (folded) => {
    const at = place(`=${folded}`);
    return under(at, files[at[0] % files.length])[0];
  };
}

/** Pairs of ideas, each with a shortest walk between them. */
export const paths = () => json<Near[][]>(file('paths'));

/** Saved solutions can contain just the stops. Read bridge labels only on reveal. */
export async function solution(path: Near[]): Promise<Near[]> {
  return Promise.all(path.map(async (step, i) => {
    if (!i || step[2]) return step;
    const from = await ideaOf(path[i - 1][0]);
    const link = [from?.w, from?.v, from?.s].flatMap((group) => group ?? []).find(([key]) => key === step[0]);
    return link ?? step;
  }));
}

export const listOfMember = ([list]: Member): List => manifest.lists[list];
export const inList = (idea: Idea, slug: string) => idea.m.filter((m) => listOfMember(m).slug === slug);

export const memberKey = ([list, local]: Member) => `${manifest.lists[list].slug}/${local}`;
export const topicMembers = (idea: Idea) => inList(idea, 'fr-topic').filter((m) => m[3] !== 'words');

/** How much stands behind a member: 1 a publisher's own word that it is the same thing, 2 a review, a chain of two
 * such words or a near match, 3 nothing but the same words. */
export type Tier = 1 | 2 | 3;
export const REVIEWED_LISTS = new Set(['fr-topic', 'gao-topic', 'crs-subject']);
export const tierOf = (how: How, slug: string): Tier =>
  how === 'words' ? 3 : how === 'close' || how === 'derived_2hop' || (how === 'same' && REVIEWED_LISTS.has(slug)) ? 2 : 1;

/** The Federal Register topic to start a connection from: the one with the most regulations, or a member topic.
 * A library heading alone is no start, because regulations are filed under topics. */
export function connectStart(idea: Idea): [key: string, name: string] | undefined {
  const [most] = [...(idea.t ?? [])].sort((a, b) => b[2] - a[2]);
  if (most) return [`fr-topic/${most[0]}`, most[1]];
  const topics = topicMembers(idea);
  const member = topics.find((m) => m[3] === '' || m[3] === 'same') ?? topics[0];
  return member && [memberKey(member), member[2]];
}

const links = (item: Item, slug: string, exact = false) => (item.e ?? [])
  .filter(([group]) => group === 'same' || (!exact && group === 'close'))
  .flatMap(([, , rows]) => rows.filter(([list]) => manifest.lists[list].slug === slug).map(([, local]) => `${slug}/${local}`));

interface Membership { idea: Idea; member: Member; bridge?: Ref }

/** Only roots are indexed by address. Require membership even when a label matches. */
export async function ideasFor(item: Item): Promise<Membership[]> {
  const { collection, slug } = manifest.lists[item.l];
  if (collection !== 'subjects' && collection !== 'world') return [];
  const key = `${slug}/${item.k}`;
  const found: Membership[] = [];
  const keep = (idea: Idea | null, bridge?: Ref) => {
    const member = idea?.m.find((m) => memberKey(m) === key);
    if (idea && member) found.push({ idea, member, bridge });
  };
  const roots = new Map<string, Ref | undefined>([key, ...links(item, 'lcsh')].map((k) => [k, undefined]));
  if (slug === 'gemet') {
    const via = links(item, 'eurovoc', true);
    const records = await Promise.all(via.map(record));
    records.forEach((other, i) => {
      if (other) for (const root of links(other, 'lcsh', true)) {
        if (!roots.get(root)) roots.set(root, [via[i], other.n]);
      }
    });
  }
  for (const idea of await Promise.all([...roots.keys()].map(ideaOf))) if (idea) keep(idea, roots.get(idea.k));
  if (!found.length) keep(await ideaNamed(item.n));
  return found;
}

// These words name an idea in some list, but in ordinary writing they rarely mean it.
const COMMON = new Set(`
  about act action activity affect agencies agency age ages air all analysis answer area art ask back bar bars base being board body book both business call can capital case
  cause center chair change changes chapter check cities city class close code company control counter countries country cover current cut data date dates day
  different do does doing down drive drop early effect end even evil eye face fact fall felt figure file first foot force form found front general go
  good ground group hand he head help high history hold home hour idea in interest is issue it large last late law laws leads left leg less letter level
  life light line list live long look low major making man many march mark match matter may mean measure meet member men method might minor minute model
  money month more most mother move must name nation nations need new note notes novel number object office old on one open order other others out over
  page paper part parties party pass people person persons place plan play point policy post power press problem process program project question raise
  rate reason record records rely report require requiring research rest result return right run same saw science second secretary section sentence service
  set shall share she side sign single small source space spot spring standard start state states stay still stop study style subject support system
  table talk test thing things three time title today top track turn two type unit united up us use used using value view walk way week well who will
  word work world worry year
`.split(/\s+/));
const LONGEST = 6;

export interface Run { text: string; idea?: number; citation?: boolean; key?: string }

/** Splits a text at the ideas it names. The longest name wins, and none runs past a stop or a line. */
export function split(text: string, find: (folded: string) => number | undefined, agencies?: (text: string) => Iterable<{ start: number; end: number; key: string }>): Run[] {
  const runs: Run[] = [];
  const prose = (piece: string) => {
    let done = 0;
    if (agencies) for (const { start, end, key } of agencies(piece)) {
      runs.push(...phrases(piece.slice(done, start), find), { text: piece.slice(start, end), key });
      done = end;
    }
    runs.push(...phrases(piece.slice(done), find));
  };
  let done = 0;
  for (const match of citationsIn(text)) {
    prose(text.slice(done, match.index));
    runs.push({ text: match[0], citation: true });
    done = match.index + match[0].length;
  }
  prose(text.slice(done));
  return runs;
}

function phrases(text: string, find: (folded: string) => number | undefined): Run[] {
  const words = [...text.matchAll(/[\p{L}\p{N}][\p{L}\p{M}\p{N}-]*(?:[’'][\p{L}\p{N}]+)*/gu)].map((m) => [m.index, m.index + m[0].length]);
  const runs: Run[] = [];
  let done = 0;
  for (let i = 0; i < words.length; i++) {
    const [start] = words[i];
    for (let size = Math.min(LONGEST, words.length - i); size; size--) {
      const end = words[i + size - 1][1];
      const said = text.slice(start, end);
      const name = fold(said);
      if (/[.,;:!?\n()"“”‘/—]|(?<!\p{L})['’]|['’](?!\p{L})/u.test(said) || name.length < 3 || (size === 1 && COMMON.has(name))) continue;
      const idea = find(name);
      if (idea === undefined) continue;
      if (start > done) runs.push({ text: text.slice(done, start) });
      runs.push({ text: said, idea });
      done = end;
      i += size - 1;
      break;
    }
  }
  if (done < text.length) runs.push({ text: text.slice(done) });
  return runs;
}

export const NAMED_COLLECTIONS = new Set(['agencies', 'laws', 'regulations']);

/** The topics to try that the narrower ideas do not already name. */
export function otherTopics({ o = [], nr = [] }: Pick<Idea, 'o' | 'nr'>): Topic[] {
  const named = new Set(nr.map(([, name]) => name.toLowerCase()));
  return o.filter(([, name]) => !named.has(name.toLowerCase()));
}

/** Whether an idea leads to regulations of its own, under a topic the Federal Register sends it to, or under a narrower idea. */
export const leadsToRules = ({ r, t, nr }: Pick<Idea, 'r' | 't' | 'nr'>) => Boolean(r || t?.length || nr?.length);

/** A translation never displaces an English hit, including an exact name or code. Given the idea, one that leads to no
 * regulation goes first only when the caller counted the agencies, laws and regulations that match, and found none. */
export const shouldShowIdeaFirst = (
  hasIdea: boolean, exactCollections: string[], foreign?: string, idea?: Pick<Idea, 'r' | 't' | 'nr'> | null, civicMatches?: number,
) => hasIdea && !foreign && !exactCollections.some((collection) => NAMED_COLLECTIONS.has(collection)) &&
  (!idea || leadsToRules(idea) || civicMatches === 0);

/** Whether two names share a word, so that a rule on eggs comes before one that only mentions them. */
export const shares = (a: string, b: string) => {
  const words = new Set(tokens(fold(a)));
  return tokens(fold(b)).some((w) => words.has(w));
};
