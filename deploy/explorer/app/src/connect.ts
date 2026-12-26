import { bytes, history, listNumber, listOf, listsOfAll, manifest, record, results, search, titles, type AgencyEvent, type Group, type Item, type Source, type Title } from './data.ts';
import { ideaNamed, inList } from './ideas.ts';

/** How one record leads to the next. The last four are links that records hold outside their list of links. */
export type Link = Group | 'laws' | 'places' | 'became' | 'was' | 'words';
/** `says` is who states the link. An agency's change carries its own date and source instead. */
export interface Near { key: string; name: string; code?: string; link: Link; sources: Source[]; event?: AgencyEvent; act?: string }

export const slugOf = (key: string) => key.slice(0, key.indexOf('/'));
export const keyOf = (item: Item) => `${manifest.lists[item.l].slug}/${item.k}`;

const HOUSE = (): Source[] => {
  const { publisher, date } = listOf('law/');
  return [['stated', publisher, date]];
};

/** Everything one record leads to, including what its page shows in a section of its own. */
export function nearOf(item: Item): Near[] {
  const own = keyOf(item);
  const found: Near[] = (item.e ?? []).flatMap(([link, sources, all]) =>
    all.map(([list, local, name, code]) => ({ key: `${manifest.lists[list].slug}/${local}`, name, code: code || undefined, link, sources: sources.map((s) => manifest.sources[s]) })));
  const once = new Map<string, Near>();
  if (listOf(own).slug === 'law')
    // A law printed only as a note under a section did not write that section.
    for (const [act, title, section] of item.x?.sections ?? []) {
      if (!section || / nt$/.test(section)) continue;
      const place = section.split(' ')[0];
      const key = `usc/${title}-${place}`;
      if (!once.has(key)) once.set(key, { key, name: `${title} U.S.C. § ${place}`, link: 'places', sources: HOUSE(), act: act ?? undefined });
    }
  if (listOf(own).slug === 'usc')
    for (const [key, name, code, act, note] of item.x?.laws ?? [])
      if (note !== 'note' && !once.has(key)) once.set(key, { key, name, code: code ?? undefined, link: 'laws', sources: HOUSE(), act: act ?? undefined });
  for (const event of item.x?.events ?? []) {
    const next = event.from.some(([key]) => key === own);
    for (const [key, name] of next ? results(event) : event.from)
      if (key !== own) once.set(key, { key, name, link: next ? 'became' : 'was', sources: [], event });
  }
  return [...found, ...once.values()];
}

interface File { things: [key: string, name: string][]; parts: [local: string, name: string, things: number[]][]; up: [number, number][]; wide: number[] }
export interface Ties {
  /** Part or thing -> what it connects to. */
  near: Map<string, Set<string>>;
  names: Map<string, string>;
  inside: Map<string, string[]>;
  /** Too common to say that two records have anything to do with each other. */
  wide: Set<string>;
}
let held: Promise<Ties> | null = null;

/** Every CFR part with its agencies, subjects and laws. About a third of a megabyte. */
export function ties(): Promise<Ties> {
  held ??= bytes(manifest.ties).then((buffer) => {
    const { things, parts, up, wide }: File = JSON.parse(new TextDecoder().decode(buffer));
    const near = new Map(things.map(([key]) => [key, new Set<string>()]));
    const names = new Map(things);
    for (const [local, name, named] of parts) {
      const part = `cfr/${local}`;
      names.set(part, name);
      near.set(part, new Set(named.map((n) => things[n][0])));
      for (const n of named) near.get(things[n][0])!.add(part);
    }
    const inside = new Map<string, string[]>();
    for (const [child, parent] of up) inside.set(things[parent][0], [...(inside.get(things[parent][0]) ?? []), things[child][0]]);
    return { near, names, inside, wide: new Set(wide.map((n) => things[n][0])) };
  });
  held.catch(() => (held = null));
  return held;
}

/** How many neighbors two records share. */
export function common({ near }: Ties, a: string, b: string): number {
  const other = near.get(b);
  return other ? [...(near.get(a) ?? [])].filter((key) => other.has(key)).length : 0;
}

/** An agency with every office inside it, the nearest first, each with the way down to it. */
function offices({ inside }: Ties, key: string): Map<string, string[]> {
  const found = new Map<string, string[]>([[key, []]]);
  for (const [at, way] of found) for (const child of inside.get(at) ?? []) if (!found.has(child)) found.set(child, [...way, child]);
  return found;
}

/** Each regulation that a record leads to, with the records on the way, which are none when the link is direct. */
function reach(all: Ties, key: string, near: Near[]): Map<string, string[][]> {
  const found = new Map<string, string[][]>();
  const add = (from: string, way: string[]) => {
    for (const part of all.near.get(from) ?? []) if (slugOf(part) === 'cfr') found.set(part, [...(found.get(part) ?? []), way]);
  };
  if (slugOf(key) === 'cfr') return new Map([[key, [[]]]]);
  for (const [office, way] of offices(all, key)) add(office, way);
  if (slugOf(key) === 'law') for (const { key: section, link } of near) if (link === 'places' && !all.wide.has(section)) add(section, [section]);
  return found;
}

/** What a person picked, and the record that regulations know it by: MeSH's Coffee leads through the Federal Register's. */
export interface End { key: string; item: Item; near: Near[]; at: string; alias?: Near }
const CIVIC = new Set(['agency', 'cfr', 'fr-topic', 'law', 'usc', 'eo']);

async function endOf(key: string): Promise<End | null> {
  const item = await record(key);
  if (!item) return null;
  const near = nearOf(item);
  const end = { key, item, near, at: key };
  if (CIVIC.has(slugOf(key))) return end;
  const alias = near.find((n) => ['agency', 'fr-topic'].includes(slugOf(n.key)) && (n.link === 'same' || n.link === 'close'));
  if (alias) return { ...end, at: alias.key, alias };
  if (listOf(key).collection !== 'subjects') return end;
  const idea = await ideaNamed(item.n);
  const topic = idea && inList(idea, 'fr-topic').find(([, , , how]) => how !== 'close');
  if (!topic) return end;
  const at = `fr-topic/${topic[1]}`;
  return { ...end, at, alias: { key: at, name: topic[2], link: 'words', sources: [] } };
}

/** One chain between the two, as addresses from the first to the second. */
export interface Way { chain: string[]; part?: string }
export type Found =
  | { kind: 'direct'; ways: Way[] }
  | { kind: 'changes'; ways: Way[] }
  /** Both lead to the same regulations. `cited` counts those with no Code section on the way. */
  | { kind: 'regulations'; ways: Way[]; cited: number }
  /** Both lead to the same records of another kind. */
  | { kind: 'shared'; ways: Way[] }
  | { kind: 'none'; counts: [number, number]; latest: [string, string][][] };

export interface Answer { a: End; b: End; found: Found; names: Map<string, string> }

const degree = ({ near }: Ties, key: string) => near.get(key)?.size ?? 0;

/** The chain of events that turned one agency into another. */
async function changes(a: End, b: End): Promise<string[] | null> {
  if (!a.item.x?.events?.length || !b.item.x?.events?.length) return null;
  const { events } = await history(a.item);
  for (const back of [false, true]) {
    const before = new Map<string, string | null>([[a.at, null]]);
    for (const [at] of before)
      for (const event of events) {
        const [from, to] = [event.from.map(([key]) => key), results(event).map(([key]) => key)];
        if ((back ? to : from).includes(at)) for (const next of back ? from : to) if (!before.has(next)) before.set(next, at);
      }
    if (before.has(b.at)) {
      const chain = [];
      for (let at: string | null = b.at; at; at = before.get(at) ?? null) chain.unshift(at);
      return chain;
    }
  }
  return null;
}

/** Nearest first: the fewest records on the way, then the ones that lead to the fewest others. */
function rank(all: Ties, ways: Way[]): Way[] {
  const cost = new Map(ways.map((way) => [way, way.chain.slice(1, -1).reduce((sum, key) => sum + Math.log2(2 + degree(all, key)), 0)]));
  return ways.sort((x, y) => x.chain.length - y.chain.length || cost.get(x)! - cost.get(y)!);
}

/**
 * How two records connect, or null when one does not exist.
 *
 * Almost any two records join up within four links, so length alone says little. What says something is one
 * regulation that both lead to: of random pairs, about 1 in 100 has one. The README has the numbers.
 */
export async function connect(first: string, second: string): Promise<Answer | null> {
  const [a, b, all] = await Promise.all([endOf(first), endOf(second), ties()]);
  if (!a || !b) return null;
  const names = new Map(all.names);
  for (const { near, item, key, alias } of [a, b]) {
    for (const n of near) names.set(n.key, n.name);
    if (alias) names.set(alias.key, alias.name);
    names.set(key, item.n);
  }
  const whole = (chain: string[]) => [...(a.alias ? [a.key] : []), ...chain, ...(b.alias ? [b.key] : [])];
  const answer = (found: Found): Answer => ({ a, b, found, names });

  if (a.near.some((n) => n.key === b.key) || b.near.some((n) => n.key === a.key)) return answer({ kind: 'direct', ways: [{ chain: [a.key, b.key] }] });
  // The same subject in two lists, or one list's name for the other.
  if (a.at === b.at) return answer({ kind: 'direct', ways: [{ chain: [...new Set([a.key, a.at, b.key])] }] });
  const ends = await Promise.all([a, b].map(async (end) => (end.alias ? nearOf((await record(end.at))!) : end.near)));
  if (ends[0].some((n) => n.key === b.at)) return answer({ kind: 'direct', ways: [{ chain: whole([a.at, b.at]) }] });
  const past = await changes(a, b);
  if (past) {
    for (const key of past) if (!names.has(key)) names.set(key, (await record(key))?.n ?? key);
    return answer({ kind: 'changes', ways: [{ chain: past }] });
  }

  const [left, right] = [reach(all, a.at, ends[0]), reach(all, b.at, ends[1])];
  const best = new Map<string, Way>();
  let cited = 0;
  for (const [part, ins] of left) {
    const outs = right.get(part);
    if (!outs) continue;
    const ways = ins.flatMap((i) => outs.map((o) => ({ part, chain: [...new Set([a.at, ...i, part, ...[...o].reverse(), b.at])] })));
    // Between a regulation and a law, each Code section on the way is an answer. Between others, each regulation is.
    if ([a.at, b.at].includes(part)) {
      ways.forEach((way, n) => best.set(`${part} ${n}`, { ...way, chain: whole(way.chain) }));
      continue;
    }
    const [near] = rank(all, ways);
    if (!near.chain.some((key, n) => n && n < near.chain.length - 1 && slugOf(key) === 'usc')) cited++;
    best.set(part, { ...near, chain: whole(near.chain) });
  }
  if (best.size) return answer({ kind: 'regulations', ways: rank(all, [...best.values()]), cited });

  // Two regulations can share a subject, a law or a writer, two laws a Code section, and two subjects a wider one.
  const both = (one: Near[], other: Near[]) => {
    const keys = new Set(other.map((n) => n.key));
    return [...new Set(one.map((n) => n.key))].filter((key) => keys.has(key) && !all.wide.has(key) && !['cfr-title', 'cfr'].includes(slugOf(key)));
  };
  const shared = both(ends[0], ends[1]).map((key) => ({ chain: whole([a.at, key, b.at]) }));
  if (!shared.length && (a.alias || b.alias)) shared.push(...both(a.near, b.near).map((key) => ({ chain: [a.key, key, b.key] })));
  if (shared.length) return answer({ kind: 'shared', ways: rank(all, shared) });
  const latest = await Promise.all([a, b].map(async ({ item, key, at }, n) => {
    if (slugOf(at) !== 'agency' || (n ? right : left).size || !item.x?.events?.length) return [];
    return (await history(item)).latest.filter(([other]) => other !== key);
  }));
  return answer({ kind: 'none', counts: [left.size, right.size], latest });
}

/** The link between two neighbors in a chain, read from the records themselves, with who states it. */
export async function linkOf(from: string, to: string, { a, b }: Answer): Promise<Near | undefined> {
  for (const { key, alias } of [a, b]) if (alias?.link === 'words' && [from, to].includes(key) && [from, to].includes(alias.key)) return { ...alias, key: to };
  const [here, there] = await Promise.all([record(from), record(to)]);
  const found = here && nearOf(here).find((n) => n.key === to);
  if (found) return found;
  const back = there && nearOf(there).find((n) => n.key === from);
  return back ? { ...back, key: to, link: BACK[back.link] ?? back.link } : undefined;
}

const BACK: Partial<Record<Link, Link>> = {
  places: 'laws', laws: 'places', became: 'was', was: 'became', parent: 'children', children: 'parent', writes: 'writtenby', writtenby: 'writes',
  authority: 'allows', allows: 'authority', subjects: 'regulations', regulations: 'subjects', broader: 'narrower', narrower: 'broader', use: 'usedfor', usedfor: 'use',
};

/** Records to offer for what someone typed, the kinds that connect through regulations first. */
export async function suggest(text: string): Promise<Title[]> {
  const [{ exact, all }, lists, idea] = await Promise.all([search(text), listsOfAll(), ideaNamed(text)]);
  const kinds = new Set([...CIVIC].map(listNumber));
  const numbers = all.filter((n) => kinds.has(lists[n])).slice(0, 60);
  const found = await titles(numbers);
  const topic = idea && inList(idea, 'fr-topic')[0];
  if (idea) {
    const [list, local, label] = topic ?? [listNumber(slugOf(idea.k)), idea.k.slice(idea.k.indexOf('/') + 1), idea.n];
    const same = found.findIndex((t) => t.list === list && t.local === local);
    if (same >= 0) numbers.splice(same, 1), found.splice(same, 1);
    numbers.unshift(-1);
    found.unshift({ list, local, label, code: null, links: 0, part: null, status: null });
  }
  // An exact name or code, then names that hold the words typed, then records that only hold them somewhere.
  const words = text.trim().toLowerCase();
  const order = (n: number, i: number) => (exact.includes(n) || (n < 0 && topic) ? 0 : found[i].label.toLowerCase().includes(words) ? 1 : 2);
  return numbers.map((n, i) => ({ title: found[i], at: order(n, i) })).sort((x, y) => x.at - y.at).slice(0, 8).map(({ title }) => title);
}
