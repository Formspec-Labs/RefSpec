import { bytes, hasEnded, history, listNumber, listOf, listsOfAll, manifest, namesFor, record, results, samBridge, search, titles, type AgencyEvent, type Group, type Item, type Ref, type Source, type Title } from './data.ts';
import { ddkNodeKey, ddkTargetForSlug, DEFAULT_DDK_LIVE_TIMEOUT_MS } from './ddkLive.ts';
import { liveGraphPathsWithStatus, type LiveGraphPath, type LiveGraphPathsStatus } from './fastGraph.ts';
import { trackDataPerf } from './telemetry.ts';
import { ideaNamed, ideasFor, memberKey, topicMembers } from './ideas.ts';
import { many, namedLawLinks } from './words.ts';
export { ddkNodeKey };

/** How one record leads to the next. The ones after `Group` are links that records hold outside their list of links. */
export type Link = Group | 'laws' | 'places' | 'named' | 'namedby' | 'moved' | 'before' | 'became' | 'handing' | 'was';
/** `says` is who states the link. An agency's change carries its own date and source instead. */
export interface Near { key: string; name: string; code?: string; link: Link; sources: Source[]; viaSam?: boolean; event?: AgencyEvent; act?: string; old?: string; parts?: number; ended?: boolean }

export const slugOf = (key: string) => key.slice(0, key.indexOf('/'));
const GEOGRAPHY_SLUGS = new Set(["county", "us-county", "us-state"]);
const GEOGRAPHY_DATASETS = new Set([...GEOGRAPHY_SLUGS].map((slug) => ddkTargetForSlug(slug)!.dataset));
/** Whether a law is one act of Congress. The House lists others only as a name for part of the Code. */
export const isAct = (key: string) => /^law\/\d+-(?:\d+|ch)/.test(key);
export const keyOf = (item: Item) => `${manifest.lists[item.l].slug}/${item.k}`;

const HOUSE = (): Source[] => {
  const { publisher, date } = listOf('law/');
  return [['stated', publisher, date]];
};

/** The House states where each section of a rewritten title went. RefSpec follows those steps to the section of today. */
const FOLLOWED = (): Source[] => [['rule', 'The House’s tables of old and new section numbers lead here.', listOf('law/').date]];

/** Everything one record leads to, including what its page shows in a section of its own. */
export function nearOf(item: Item): Near[] {
  const own = keyOf(item);
  const viaSam = samBridge(item);
  const found: Near[] = (item.e ?? []).flatMap(([link, ids, all]) => {
    const sources = ids.map((s) => manifest.sources[s]);
    return all.map(([list, local, name, code]) => ({
      key: `${manifest.lists[list].slug}/${local}`, name, code: code || undefined, link, sources, viaSam: viaSam(link, sources, local), ended: (link === 'writes' && slugOf(own) === 'agency' && Boolean(item.s)) || undefined,
    }));
  });
  const once = new Map<string, Near>();
  for (const [place, act, name] of item.x?.wrote ?? []) once.set(`usc/${place}`, { key: `usc/${place}`, name, link: 'places', sources: HOUSE(), act: act ?? undefined });
  for (const [place, act, old, parts, name] of item.x?.moved ?? []) once.set(`usc/${place}`, { key: `usc/${place}`, name, link: 'moved', sources: FOLLOWED(), act: act ?? undefined, old, parts });
  for (const [key, name, code, act, old, parts] of item.x?.before ?? []) once.set(key, { key, name, code: code ?? undefined, link: 'before', sources: FOLLOWED(), act: act ?? undefined, old, parts });
  if (slugOf(own) === 'law' && !isAct(own)) for (const [key, name] of namedLawLinks(namesFor('law', item.x?.names).laws)) once.set(key, { key, name, link: 'named', sources: HOUSE() });
  if (listOf(own).slug === 'usc')
    for (const [key, name, code, act, note, state] of item.x?.laws ?? [])
      if (note !== 'note' && !state && !once.has(key)) once.set(key, { key, name, code: code ?? undefined, link: 'laws', sources: HOUSE(), act: act ?? undefined });
  for (const event of item.x?.events ?? []) {
    const next = event.from.some(([key]) => key === own);
    for (const [key, name] of next ? results(event) : event.from)
      if (key !== own) once.set(key, { key, name, link: !next ? 'was' : event.open ? 'handing' : 'became', sources: [], event });
  }
  return [...found, ...once.values()];
}

interface File { things: [key: string, name: string][]; parts: [local: string, name: string, things: number[], inside: number[]][]; up: [number, number][]; wide: number[] }
export interface Ties {
  partCount: number;
  /** Part or thing -> what it connects to. */
  near: Map<string, Set<string>>;
  /** Code section -> regulations that cite a range around it without naming it. */
  spans: Map<string, Set<string>>;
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
    const spans = new Map<string, Set<string>>();
    for (const [local, name, named, inside] of parts) {
      const part = `cfr/${local}`;
      names.set(part, name);
      near.set(part, new Set(named.map((n) => things[n][0])));
      for (const n of named) near.get(things[n][0])!.add(part);
      for (const n of inside) spans.set(things[n][0], (spans.get(things[n][0]) ?? new Set()).add(part));
    }
    const inside = new Map<string, string[]>();
    for (const [child, parent] of up) inside.set(things[parent][0], [...(inside.get(things[parent][0]) ?? []), things[child][0]]);
    return { partCount: parts.length, near, spans, names, inside, wide: new Set(wide.map((n) => things[n][0])) };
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

/** False when a law's old section was split or partly repealed, so its words may not have gone where the link leads. */
const sure = ({ parts = 1 }: Near) => parts === 1;

/** Where a law's own words stand in the Code. `loose` adds the places that may hold only a part of them. */
const placesOf = (key: string, near: Near[], loose = false) => (slugOf(key) === 'law' ? near.filter((n) => ['places', 'named', 'moved'].includes(n.link) && (loose || sure(n))).map((n) => n.key) : []);

/**
 * Each regulation that a record leads to, with the records on the way, which are none when the link is direct.
 * Two records say little by sharing a common section, so `common` ones count only when a law is asked about alone,
 * or when the law is only the House's name for that section, as the Freedom of Information Act is for 5 U.S.C. 552.
 */
function reach(all: Ties, key: string, near: Near[], { loose = false, common = false } = {}): Map<string, string[][]> {
  const found = new Map<string, string[][]>();
  const add = (from: string, way: string[]) => {
    for (const part of [...(all.near.get(from) ?? []), ...(loose ? (all.spans.get(from) ?? []) : [])]) if (slugOf(part) === 'cfr') found.set(part, [...(found.get(part) ?? []), way]);
  };
  if (slugOf(key) === 'cfr') return new Map([[key, [[]]]]);
  for (const [office, way] of offices(all, key)) add(office, way);
  for (const place of placesOf(key, near, loose)) if (common || !isAct(key) || !all.wide.has(place)) add(place, [place]);
  return found;
}

/** Whether every section that a law wrote is one that many departments cite. */
export const onlyCommon = (all: Ties, key: string, near: Near[]) => {
  const places = placesOf(key, near);
  return slugOf(key) === 'law' && places.length > 0 && places.every((place) => all.wide.has(place));
};

/** How many regulations cite a law or a Code section that it wrote or changed, and how many with the ones that cite a range around one. */
export async function cites(item: Item): Promise<[named: number, all: number]> {
  const all = await ties();
  const [named, ranged] = [false, true].map((loose) => reach(all, keyOf(item), nearOf(item), { loose, common: true }).size);
  return [named, ranged];
}

/** For a law that the House lists only by name: how many regulations cite the name, and how many a section that has it. */
export async function citesName(item: Item): Promise<[name: number, sections: number]> {
  const { near } = await ties();
  const citing = (keys: string[]) => new Set(keys.flatMap((key) => [...(near.get(key) ?? [])].filter((part) => slugOf(part) === 'cfr'))).size;
  return [citing([keyOf(item)]), citing(nearOf(item).filter(({ link }) => link === 'named').map(({ key }) => key))];
}

/** The record a person picked, and the relationship used to reach its agency or topic. */
export interface End { key: string; item: Item; near: Near[]; at: string; through?: Near; via?: Ref[]; ended?: boolean }
const CIVIC = new Set(['agency', 'cfr', 'fr-topic', 'law', 'usc', 'eo']);
export { CIVIC };
export const CONNECTABLE_ROSTERS = new Set(['ecfr-agency', 'omb-form', 'regsgov', 'sam-org', 'opm-agency', 'treasury-account']);

async function endOf(key: string): Promise<End | null> {
  const [item, all] = await Promise.all([record(key), ties()]);
  if (!item) return null;
  const near = nearOf(item);
  const end = { key, item, near, at: key };
  const slug = slugOf(key);
  if (CIVIC.has(slug)) return end;
  if (CONNECTABLE_ROSTERS.has(slug)) {
    const agencies = near.filter((n) => slugOf(n.key) === 'agency');
    let through: Near | undefined;
    if (slug === 'omb-form') through = agencies.find((n) => n.link === 'runby');
    else if (slug === 'treasury-account') {
      const holders = new Map(agencies.filter((n) => n.link === 'holders').map((n) => [n.key, n]));
      if (holders.size === 1) [through] = holders.values();
    } else {
      [through] = agencies.filter((n) => n.link === 'same' || n.link === 'close')
        .sort((x, y) => degree(all, y.key) - degree(all, x.key));
    }
    return through ? { ...end, at: through.key, through } : end;
  }
  // A heading can match two topics. The one with the most regulations says the most.
  const [through] = near.filter((n) => ['agency', 'fr-topic'].includes(slugOf(n.key)) && (n.link === 'same' || n.link === 'close')).sort((x, y) => degree(all, y.key) - degree(all, x.key));
  if (through) return { ...end, at: through.key, through };
  // Keep each published or reviewed hop in the chain. A close match is not
  // transitive, and an identical spelling alone gives us no path (REF-104).
  const candidates: End[] = [];
  for (const { idea, member, bridge } of await ideasFor(item)) {
    if (member[3] === 'words') continue;
    const topics = topicMembers(idea);
    if (!topics.length) continue;
    const via: Ref[] = [];
    if (member[3] === 'derived_2hop') {
      if (!bridge || GEOGRAPHY_SLUGS.has(slugOf(bridge[0]))) continue;
      via.push(bridge);
    } else if (idea.k !== key && !near.some((n) => n.key === idea.k && (n.link === 'same' || n.link === 'close'))) continue;
    if (idea.k !== key) {
      if (GEOGRAPHY_SLUGS.has(slugOf(idea.k))) continue;
      via.push([idea.k, idea.n]);
    }
    // A reviewed topic can exist without any rule currently filed under it.
    const heading = idea.k === key ? item : await record(idea.k);
    if (!heading) continue;
    const root = heading === item ? near : nearOf(heading);
    for (const topic of topics) {
      const at = memberKey(topic);
      const edge = root.find((n) => n.key === at && (n.link === 'same' || n.link === 'close'));
      if (edge) candidates.push({ ...end, at, through: edge, via });
    }
  }
  return candidates.sort((a, b) => degree(all, b.at) - degree(all, a.at))[0] ?? end;
}

/** One chain between the two, as addresses from the first to the second. */
export interface Way { chain: string[]; part?: string }
export type Found =
  | { kind: 'direct'; ways: Way[] }
  | { kind: 'changes'; ways: Way[] }
  /** One is an office somewhere inside the other. */
  | { kind: 'inside'; ways: Way[]; outer: string; inner: string }
  /** Both lead to the same regulations. `cited` counts those with no Code section on the way. */
  | { kind: 'regulations'; ways: Way[]; cited: number }
  /** The regulation cites a range around a section, or the law's section was split or partly repealed in a rewrite. */
  | { kind: 'range'; ways: Way[] }
  /** Both lead to the same records of another kind. */
  | { kind: 'shared'; ways: Way[] }
  | { kind: 'none'; counts: [number, number]; latest: [string, string][][]; common: string[][] };

export interface Answer { a: End; b: End; found: Found; names: Map<string, string> }

function catalogNode(key: string) {
  const slug = slugOf(key);
  const target = ddkTargetForSlug(slug);
  const parts = target && ddkNodeKey(slug, key.slice(slug.length + 1));
  return parts && target ? { dataset: target.dataset, key: parts } : null;
}

/** What a live search left open, in one sentence. Nothing when it read every route and held no link back. */
export function liveNote({ paths, unread, filteredWithheld }: LiveGraphPathsStatus): string | undefined {
  const open = [
    unread && 'stopped before it had checked every route',
    filteredWithheld > 0 && `held back ${many(filteredWithheld, 'link')} under its filter`,
  ].filter(Boolean);
  if (!open.length) return undefined;
  const means = paths.length ? 'Other routes may exist, some of them shorter.' : 'That no route is shown here does not prove that none exists.';
  return `The live catalog search ${open.join(' and ')}. ${means}`;
}

/** Run only after the static answer. Changing either endpoint cancels the optional lookup. A search that failed, or
 * that read every route and found none, shows nothing. One that stopped early or held links back says so. */
export function watchLivePaths(a: string, b: string, kind: Found['kind'], show: (paths: LiveGraphPath[], note?: string) => void) {
  if (kind !== 'none' && kind !== 'range') return;
  const start = catalogNode(a), target = catalogNode(b);
  if (!start || !target) return;
  const controller = new AbortController();
  const started = performance.now();
  liveGraphPathsWithStatus({ start, target, direction: 'both', maxHops: 4, limit: 3 }, {
    timeoutMs: DEFAULT_DDK_LIVE_TIMEOUT_MS, signal: controller.signal,
  }).then((found) => {
    if (controller.signal.aborted) return;
    const latency_ms = Math.round(performance.now() - started);
    if (!found) {
      trackDataPerf({ surface: 'connect', route_template: '/connect/', engine_path: 'connect-live', status: 'error', latency_ms });
      return;
    }
    const paths = found.paths.filter(({ hops }) =>
      !hops.slice(0, -1).some(({ target }) => GEOGRAPHY_DATASETS.has(target.dataset)));
    const note = liveNote({ ...found, paths });
    trackDataPerf({
      surface: 'connect',
      route_template: '/connect/',
      engine_path: 'connect-live',
      status: paths.length ? 'ok' : note ? 'partial' : 'zero',
      latency_ms,
    });
    if (paths.length || note) show(paths, note);
  }).catch(() => {
    if (controller.signal.aborted) return;
    trackDataPerf({
      surface: 'connect',
      route_template: '/connect/',
      engine_path: 'connect-live',
      status: 'error',
      latency_ms: Math.round(performance.now() - started),
    });
  }); // A live lookup never replaces the static answer.
  return () => controller.abort();
}

/** Require a named authority on every regulation in the pair. A range alone never qualifies. */
export function namedAuthorities({ a, b, found }: Answer): Set<string> {
  if (found.kind !== 'shared' && found.kind !== 'regulations') return new Set();
  const parts = [a, b].filter((end) => slugOf(end.key) === 'cfr');
  if (!parts.length || (parts.length === 1 && ![a, b].some((end) => slugOf(end.key) === 'law'))) return new Set();
  const named = parts.map((end) => new Set(end.near.filter((edge) => edge.link === 'authority').map((edge) => edge.key)));
  return new Set(found.ways.flatMap(({ chain }) => chain.slice(1, -1).filter((key) => named.every((set) => set.has(key)))));
}

const degree = ({ near }: Ties, key: string) => near.get(key)?.size ?? 0;

/** The chain of events that turned one agency into another. */
async function changes(a: Item, b: Item): Promise<string[] | null> {
  if (!a.x?.events?.length || !b.x?.events?.length) return null;
  const { events } = await history(a);
  for (const back of [false, true]) {
    const before = new Map<string, string | null>([[keyOf(a), null]]);
    for (const [at] of before)
      for (const event of events) {
        const [from, to] = [event.from.map(([key]) => key), results(event).map(([key]) => key)];
        if ((back ? to : from).includes(at)) for (const next of back ? from : to) if (!before.has(next)) before.set(next, at);
      }
    if (before.has(keyOf(b))) {
      const chain = [];
      for (let at: string | null = keyOf(b); at; at = before.get(at) ?? null) chain.unshift(at);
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
  for (const { near, item, key, through, via } of [a, b]) {
    for (const [k, label] of via ?? []) names.set(k, label);
    for (const n of near) names.set(n.key, n.name);
    if (through) names.set(through.key, through.name);
    names.set(key, item.n);
  }
  const lead = (end: End) => end.through ? [end.key, ...(end.via ?? []).map(([k]) => k)] : [];
  const whole = (chain: string[]) => [...lead(a), ...chain, ...lead(b).reverse()];
  const answer = (found: Found): Answer => ({ a, b, found, names });

  if (a.near.some((n) => n.key === b.key) || b.near.some((n) => n.key === a.key)) return answer({ kind: 'direct', ways: [{ chain: [a.key, b.key] }] });
  // Both selections lead to the same record. Keep the relationship from each selection.
  if (a.at === b.at) {
    const left = [...lead(a), a.at];
    const right = [...lead(b), b.at];
    const meet = left.find((k) => right.includes(k))!;
    const chain = [...left.slice(0, left.indexOf(meet)), meet, ...right.slice(0, right.indexOf(meet)).reverse()];
    return answer({ kind: 'direct', ways: [{ chain }] });
  }
  // An agency's code or a library heading stands for the record that holds its history and its rules.
  const items = await Promise.all([a, b].map(async (end) => (end.through ? (await record(end.at))! : end.item)));
  [a.ended, b.ended] = await Promise.all(items.map(hasEnded));
  const ends = items.map(nearOf);
  for (const n of ends.flat()) if (!names.has(n.key)) names.set(n.key, n.name);
  if (ends[0].some((n) => n.key === b.at)) return answer({ kind: 'direct', ways: [{ chain: whole([a.at, b.at]) }] });
  const past = await changes(items[0], items[1]);
  if (past) {
    for (const key of past) if (!names.has(key)) names.set(key, (await record(key))?.n ?? key);
    return answer({ kind: 'changes', ways: [{ chain: whole(past) }] });
  }

  for (const [outer, inner] of [[a.at, b.at], [b.at, a.at]]) {
    const way = offices(all, outer).get(inner);
    if (way) return answer({ kind: 'inside', outer, inner, ways: [{ chain: whole(outer === a.at ? [outer, ...way] : [outer, ...way].reverse()) }] });
  }

  const meet = (left: Map<string, string[][]>, right: Map<string, string[][]>) => {
    const best = new Map<string, Way>();
    let cited = 0;
    // An end can be the regulation itself. A section that both laws wrote stays on both sides of the regulation.
    const joined = (chain: string[]) => chain.filter((key, n) => key !== chain[n - 1]);
    for (const [part, ins] of left) {
      const outs = right.get(part);
      if (!outs) continue;
      const ways = ins.flatMap((i) => outs.map((o) => ({ part, chain: joined([a.at, ...i, part, ...[...o].reverse(), b.at]) })));
      // Between a regulation and a law, each Code section on the way is an answer. Between others, each regulation is.
      if ([a.at, b.at].includes(part)) {
        ways.forEach((way, n) => best.set(`${part} ${n}`, { ...way, chain: whole(way.chain) }));
        continue;
      }
      const [near] = rank(all, ways);
      if (!near.chain.some((key, n) => n && n < near.chain.length - 1 && slugOf(key) === 'usc')) cited++;
      best.set(part, { ...near, chain: whole(near.chain) });
    }
    return { best, cited };
  };
  // Two laws that meet at a section every department cites have little in common. A law that wrote nothing else and an
  // agency or a subject do: the agency's own rules rest on it.
  const meets = [0, 1].map((n) => onlyCommon(all, [a, b][n].at, ends[n]) && !['law', 'usc', 'cfr'].includes(slugOf([b, a][n].at)));
  const [left, right] = [a, b].map(({ at }, n) => reach(all, at, ends[n], { common: meets[n] }));
  const { best, cited } = meet(left, right);
  if (best.size) return answer({ kind: 'regulations', ways: rank(all, [...best.values()]), cited });

  // Two regulations can share a subject, a law or a writer, two laws a Code section, and two subjects a wider one.
  // Citing the same section says little: 362 sections cite the one on open records. A range that takes one in is weaker still.
  const both = (one: Near[], other: Near[]) => {
    const [mine, theirs] = [one, other].map((all) => new Set(all.filter((n) => sure(n) && !['cites', 'citedby', 'spans', 'spanned'].includes(n.link)).map((n) => n.key)));
    return [...mine].filter((key) => theirs.has(key) && !all.wide.has(key) &&
      !GEOGRAPHY_SLUGS.has(slugOf(key)) && !['cfr-title', 'cfr'].includes(slugOf(key)));
  };
  const shared = both(ends[0], ends[1]).map((key) => ({ chain: whole([a.at, key, b.at]) }));
  if (!shared.length && (a.through || b.through)) shared.push(...both(a.near, b.near).map((key) => ({ chain: [a.key, key, b.key] })));
  if (shared.length) return answer({ kind: 'shared', ways: rank(all, shared) });
  const range = meet(reach(all, a.at, ends[0], { loose: true, common: meets[0] }), reach(all, b.at, ends[1], { loose: true, common: meets[1] })).best;
  if (range.size) return answer({ kind: 'range', ways: rank(all, [...range.values()]) });
  const latest = await Promise.all(items.map(async (item, n) => {
    const at = keyOf(item);
    if (slugOf(at) !== 'agency' || (n ? right : left).size || !item.x?.events?.length) return [];
    // Only an agency that writes regulations today can answer better than this one.
    const line = new Map<string, string>([[at, item.n]]);
    for (const event of (await history(item)).events) if (event.from.some(([key]) => line.has(key))) for (const [key, name] of results(event)) line.set(key, name);
    return [...line].filter(([other]) => other !== at && reach(all, other, []).size);
  }));
  const common = [a, b].map(({ at }, n) => (isAct(at) && !meets[n] ? placesOf(at, ends[n]).filter((place) => all.wide.has(place)) : []));
  return answer({ kind: 'none', counts: [left.size, right.size], latest, common });
}

/** The link between two neighbors in a chain, read from the records themselves, with who states it. */
export async function linkOf(from: string, to: string): Promise<Near | undefined> {
  const [here, there] = await Promise.all([record(from), record(to)]);
  const found = here && nearOf(here).find((n) => n.key === to);
  if (found) return found.link === 'writtenby' ? { ...found, ended: await hasEnded(there!) } : found;
  const back = there && nearOf(there).find((n) => n.key === from);
  return back ? { ...back, key: to, link: back.link === 'was' && back.event?.open ? 'handing' : BACK[back.link] ?? back.link } : undefined;
}

const BACK: Partial<Record<Link, Link>> = {
  places: 'laws', laws: 'places', named: 'namedby', namedby: 'named', moved: 'before', before: 'moved', became: 'was', handing: 'was', was: 'became', parent: 'children', children: 'parent', writes: 'writtenby', writtenby: 'writes',
  authority: 'allows', allows: 'authority', spans: 'spanned', spanned: 'spans', cites: 'citedby', citedby: 'cites', subjects: 'regulations', regulations: 'subjects', broader: 'narrower', narrower: 'broader', use: 'usedfor', usedfor: 'use',
  runby: 'forms', forms: 'runby', accounts: 'holders', holders: 'accounts',
};

/** A record worth picking next, with how many regulations it shares and, for a surprise, the one that ties it. */
export interface Offer { key: string; name: string; count: number; through?: string; home?: string }
export interface Offers { strong: Offer[]; odd: Offer[] }

const isAgency = (key: string) => /agency$/.test(slugOf(key));
let homes: { all: Ties; of: Map<string, [department: string, share: number]>; reach: Map<string, Set<string>>; routine: Set<string> } | null = null;

/** The department that writes most of a thing's regulations, with its share of them, and every regulation it leads to. */
function homesOf(all: Ties) {
  if (homes?.all === all) return homes;
  const above = new Map([...all.inside].flatMap(([parent, children]) => children.map((child) => [child, parent] as const)));
  const top = (key: string) => {
    const seen = new Set<string>();
    while (above.has(key) && !seen.has(key)) {
      seen.add(key);
      key = above.get(key)!;
    }
    return key;
  };
  const found = { all, of: new Map<string, [string, number]>(), reach: new Map<string, Set<string>>(), routine: new Set<string>() };
  for (const [key, parts] of all.near) {
    if (slugOf(key) === 'cfr' || slugOf(key) === 'ecfr-agency') continue;
    found.reach.set(key, isAgency(key) ? new Set(reach(all, key, []).keys()) : parts);
    if (isAgency(key)) {
      found.of.set(key, [top(key), 1]);
      continue;
    }
    const uses = new Map<string, number>();
    for (const part of parts) for (const writer of new Set([...all.near.get(part)!].filter(isAgency).map(top))) uses.set(writer, (uses.get(writer) ?? 0) + 1);
    const [first] = [...uses].sort((x, y) => y[1] - x[1]);
    if (first) found.of.set(key, [first[0], first[1] / parts.size]);
  }
  // Every agency has its own "Program fraud civil remedies". A title that many parts carry is routine.
  const titles = new Map<string, string[]>();
  for (const key of all.near.keys()) if (slugOf(key) === 'cfr') {
    const title = all.names.get(key)!.toLowerCase();
    titles.set(title, [...(titles.get(title) ?? []), key]);
  }
  for (const same of titles.values()) if (same.length > 2) same.forEach((key) => found.routine.add(key));
  return (homes = found);
}

const STRONG: Record<string, number> = { 'fr-topic': 3, law: 2, agency: 1 };
const SURPRISES = 4;

/**
 * What to pick next to a record. The strong ones share the most regulations, for how common they are.
 * The surprising ones belong mostly to another department, yet one to three regulations reach across.
 */
export async function offers(key: string): Promise<Offers> {
  const [end, all] = await Promise.all([endOf(key), ties()]);
  if (!end) return { strong: [], odd: [] };
  const near = end.through ? nearOf((await record(end.at))!) : end.near;
  const { of, reach: reached, routine } = homesOf(all);
  const mine = new Set(reach(all, end.at, near).keys());
  // Next to one regulation, what it cites and who writes it are the ties worth showing.
  const linked = new Set(slugOf(end.at) === 'cfr' ? [] : near.map((n) => n.key));
  const uses = new Map<string, number>();
  for (const part of mine) for (const writer of [...(all.near.get(part) ?? [])].filter((k) => of.has(k) && isAgency(k))) uses.set(of.get(writer)![0], (uses.get(of.get(writer)![0]) ?? 0) + 1);
  const home = of.get(end.at)?.[0] ?? [...uses].sort((x, y) => y[1] - x[1])[0]?.[0];

  const strong: (Offer & { score: number })[] = [];
  const odd: (Offer & { score: number })[] = [];
  for (const [other, parts] of reached) {
    if (other === end.at || linked.has(other) || !(slugOf(other) in STRONG)) continue;
    const both = [...parts].filter((part) => mine.has(part));
    const [department, share] = of.get(other) ?? ['', 0];
    if (!both.length || !department) continue;
    const offer = { key: other, name: all.names.get(other)!, count: both.length };
    // An agency's own offices and the departments above it are no news.
    if (share >= 0.3 && (both.length > 1 || mine.size < 10) && !(isAgency(end.at) && isAgency(other) && department === home)) strong.push({ ...offer, score: both.length * Math.log2((both.length * all.partCount) / (mine.size * parts.size)) });
    if (slugOf(other) === 'law' || both.length > 3 || parts.size < 8 || both.length / parts.size > 0.2 || share < 0.5 || department === home) continue;
    // A part that names a dozen things ties them only loosely, and a one-word name says nothing.
    const [through] = both.filter((part) => degree(all, part) < 14 && !routine.has(part) && all.names.get(part)!.includes(' ')).sort((x, y) => degree(all, x) - degree(all, y));
    if (through) odd.push({ ...offer, through: all.names.get(through), home: isAgency(other) ? undefined : all.names.get(department), score: (share * Math.log2(parts.size)) / (1 + Math.log2(degree(all, through))) });
  }
  const best = <T extends { score: number }>(some: T[]) => some.sort((x, y) => y.score - x.score);
  const kinds = new Map<string, number>();
  const first = best(strong).filter(({ key: k }) => {
    kinds.set(slugOf(k), (kinds.get(slugOf(k)) ?? 0) + 1);
    return kinds.get(slugOf(k))! <= STRONG[slugOf(k)];
  });
  // One surprise for each regulation and each department, so that four of them say four things.
  const told = new Set<string>(first.map((offer) => offer.key));
  const second = best(odd).filter(({ key: k, through }) => {
    const said = [k, through!, of.get(k)![0]];
    if (said.some((one) => told.has(one))) return false;
    said.forEach((one) => told.add(one));
    return true;
  });
  const plain = ({ score: _, ...offer }: Offer & { score: number }): Offer => offer;
  // The ties hold only the laws that a regulation cites by name. The full count adds the ones it reaches through a Code section.
  const counts = await shares(key, first.map((offer) => offer.key));
  return { strong: first.map((offer, n) => ({ ...plain(offer), count: counts[n] })), odd: second.slice(0, SURPRISES).map(plain) };
}

/** Places to start: what leads to the most regulations, of each kind. */
export async function openers(): Promise<Offer[]> {
  const all = await ties();
  const { of, reach: reached } = homesOf(all);
  const sizes = [...reached].map(([key, parts]) => ({ key, name: all.names.get(key)!, count: parts.size })).sort((x, y) => y.count - x.count);
  return Object.keys(STRONG).flatMap((slug) => sizes.filter(({ key }) => slugOf(key) === slug && (of.get(key)?.[1] ?? 0) >= 0.3).slice(0, 2));
}

/** How many regulations each of these records shares with the one already picked. */
export async function shares(key: string, others: string[]): Promise<number[]> {
  const [all, ...ends] = await Promise.all([ties(), ...[key, ...others].map(endOf)]);
  const sets = await Promise.all(ends.map(async (end) => new Set(end ? reach(all, end.at, end.through ? nearOf((await record(end.at))!) : end.near).keys() : [])));
  return sets.slice(1).map((set) => [...set].filter((part) => sets[0].has(part)).length);
}

/** Records to offer for what someone typed, the kinds that connect through regulations first. */
export async function suggest(text: string): Promise<Title[]> {
  const [{ exact, all }, lists, idea] = await Promise.all([search(text), listsOfAll(), ideaNamed(text)]);
  const kinds = new Set([...CIVIC, ...CONNECTABLE_ROSTERS].map(listNumber).filter((n) => n >= 0));
  const civic = new Set([...CIVIC].map(listNumber));
  const exactNumbers = new Set(exact);
  const numbers = all.filter((n) => kinds.has(lists[n])).slice(0, 60);
  const found = await titles(numbers);
  const topic = idea && topicMembers(idea)[0];
  if (idea && !(idea.foreign && all.length)) {
    const [list, local, label] = topic ?? [listNumber(slugOf(idea.k)), idea.k.slice(idea.k.indexOf('/') + 1), idea.n];
    const same = found.findIndex((t) => t.list === list && t.local === local);
    if (same >= 0) numbers.splice(same, 1), found.splice(same, 1);
    numbers.unshift(-1);
    found.unshift({ list, local, label, code: null, links: 0, part: null, status: null });
  }
  // An exact name or code, then names that hold the words typed, then records that only hold them somewhere.
  const words = text.trim().toLowerCase();
  const order = (n: number, i: number) => {
    if (n < 0 && topic) return 0;
    if (exactNumbers.has(n)) return civic.has(found[i].list) ? 0 : 1;
    return found[i].label.toLowerCase().includes(words) ? 2 : 3;
  };
  return numbers.map((n, i) => ({ title: found[i], at: order(n, i) })).sort((x, y) => x.at - y.at).slice(0, 8).map(({ title }) => title);
}
