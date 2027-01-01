import { json, manifest } from './data.ts';
import { fold, inTitle, STOP, titled, tokens, withoutCitations } from './text.ts';
import { meanings } from './tries.ts';
import { url } from './ui.tsx';

interface TiesData {
  things: [key: string, name: string, code?: string | null][];
  parts: [local: string, name: string, named: number[], spans: number[]][];
  up: [child: number, parent: number][];
  writers?: [child: number, parent: number][];
  wide: number[];
}

export interface CompoundAnswer {
  anchors: { key: string; name: string }[];
  residual: string;
  parts: { key: string; local: string; name: string; via?: string }[];
  connectUrl?: string;
}

const CIVIC = new Set(['agency', 'ecfr-agency', 'law', 'fr-topic', 'eo']);
const agency = (key: string) => key.startsWith('agency/') || key.startsWith('ecfr-agency/');
const CUES = new Map([
  ...['rule', 'rules', 'regulation', 'regulations', 'cfr'].map((word) => [word, 'cfr'] as const),
  ...['law', 'laws', 'statute', 'statutes', 'act'].map((word) => [word, 'law'] as const),
  ...['agency', 'agencies', 'department'].map((word) => [word, 'agency'] as const),
  ...['order', 'orders'].map((word) => [word, 'eo'] as const),
]);

const CODE_WORDS = new Set([...STOP, ...'about id aid us go so no all ice'.split(' ')]);
const TOPIC = 'fr-topic/';

function indexTies({ things, parts, up, writers = [], wide: stops }: TiesData) {
  const names = new Map<string, number | null>();
  const codes = new Map<string, number | null>();
  const topics = new Map<string, number>();
  const civic = new Uint8Array(things.length);
  const wide = new Set(stops);
  let maxWords = 0;
  const add = (index: Map<string, number | null>, name: string, n: number) => {
    if (!name) return;
    maxWords = Math.max(maxWords, name.split(' ').length);
    if (!index.has(name)) {
      index.set(name, n);
      return;
    }
    const prev = index.get(name);
    if (prev === n || prev === null || prev === undefined) return;
    const prevSlug = things[prev][0].slice(0, things[prev][0].indexOf('/'));
    const nextSlug = things[n][0].slice(0, things[n][0].indexOf('/'));
    if (prevSlug === 'agency' && nextSlug === 'ecfr-agency') return;
    if (prevSlug === 'ecfr-agency' && nextSlug === 'agency') {
      index.set(name, n);
      return;
    }
    index.set(name, null);
  };
  things.forEach(([key, name, code], n) => {
    const slug = key.slice(0, key.indexOf('/'));
    if (!CIVIC.has(slug)) return;
    civic[n] = 1;
    const words = fold(name);
    add(names, words, n);
    if (slug === 'law') add(names, words.replace(/\s+of (?:18|19|20)\d{2}$/, ''), n);
    if (key.startsWith(TOPIC)) topics.set(key.slice(TOPIC.length), n);
    if (slug !== 'agency' || !code) return;
    const short = tokens(code).join(' ');
    if (short.length >= 2 && !CODE_WORDS.has(short)) add(codes, short, n);
  });

  const children = new Map<number, number[]>();
  for (const [child, parent] of [...up, ...writers]) {
    if (wide.has(child) || wide.has(parent) || !agency(things[child][0]) || !agency(things[parent][0])) continue;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent)!.push(child);
  }

  const byThing: (number[] | undefined)[] = Array(things.length);
  // Count a word once per regulation in the ties file. No word shards are needed.
  const frequency = new Map<string, number>();
  parts.forEach(([, name, named], part) => {
    for (const word of new Set(fold(name).split(' '))) frequency.set(word, (frequency.get(word) ?? 0) + 1);
    for (const thing of named) {
      if (civic[thing] && !wide.has(thing)) (byThing[thing] ??= []).push(part);
    }
  });

  const rare = (word: string) => Math.log(parts.length / (frequency.get(fold(word)) ?? parts.length)) >= 2.5;
  return { things, parts, wide, children, byThing, names, codes, topics, maxWords, rare };
}

type Index = ReturnType<typeof indexTies>;
let held: { name: string; pending: Promise<Index> } | undefined;

function loadIndex(name: string): Promise<Index> {
  if (held?.name === name) return held.pending;
  const pending = json<TiesData>(name).then(indexTies);
  held = { name, pending };
  pending.catch(() => { if (held?.pending === pending) held = undefined; });
  return pending;
}

function understand(text: string, { names, codes, things, maxWords }: Index) {
  const words = tokens(text);
  const folded = fold(text).split(' ');
  const anchors = new Set<number>();
  let targetType: 'cfr' | 'law' | 'agency' | 'eo' | null = null;
  const remaining: { word: string; topic?: number }[] = [];
  let boilerplate = false;
  for (let at = 0; at < words.length;) {
    let matched = false;
    for (let length = Math.min(maxWords, words.length - at); length > 0; length--) {
      const name = folded.slice(at, at + length).join(' ');
      const code = words.slice(at, at + length).join(' ');
      const entity = names.has(name) ? names.get(name) : codes.get(code);
      if (entity == null) continue;
      // A one-word topic can belong to a longer published subject name.
      if (length === 1 && things[entity][0].startsWith(TOPIC)) remaining.push({ word: words[at], topic: entity });
      else anchors.add(entity);
      at += length;
      matched = true;
      break;
    }
    if (matched) continue;
    const word = words[at];
    if (word === 'rule' && words[at + 1] === 'making') {
      boilerplate = true;
      at += 2;
      continue;
    }
    const cue = CUES.get(word);
    if (cue) targetType = cue === 'cfr' ? targetType ?? cue : cue;
    else if (STOP.has(word) || word === 'about' || word === 'rulemaking') boilerplate = true;
    else remaining.push({ word });
    at++;
  }
  return { anchors, targetType, remaining, boilerplate };
}

function reachable({ children, byThing, things }: Index, anchor: number) {
  const offices = new Set([anchor]);
  const reached = new Map<number, string | undefined>();
  for (const office of offices) {
    for (const part of byThing[office] ?? []) {
      if (!reached.has(part)) reached.set(part, office === anchor ? undefined : things[office][1]);
    }
    for (const child of children.get(office) ?? []) offices.add(child);
  }
  return reached;
}

async function ideaEvidence(text: string) {
  const parts = new Map<string, string>();
  const topics = new Set<string>();
  if (text && manifest.ideas) {
    const { idea, second } = await meanings(text);
    for (const hit of [idea, second]) {
      for (const [local, , , name] of hit?.p ?? []) if (!parts.has(local)) parts.set(local, name);
      for (const [local, , , see] of hit?.t ?? []) if (!see) topics.add(local);
    }
  }
  return { parts, topics };
}

// Try a short subject phrase with one published topic and a remaining qualifier.
async function subjectAnchor(words: string[], index: Index) {
  for (let length = Math.min(3, words.length - 1); length >= 2; length--) {
    const { topics } = await ideaEvidence(words.slice(0, length).join(' '));
    const anchors = [...topics].map((key) => index.topics.get(key)).filter(
      (n) => n !== undefined && index.byThing[n]?.length,
    );
    if (anchors.length === 1) return { anchor: anchors[0]!, rest: words.slice(length) };
  }
}

function matches(index: Index, part: number, residual: string, words: string[], evidence: Awaited<ReturnType<typeof ideaEvidence>>) {
  const [local, name, named] = index.parts[part];
  const overlap = words.filter(inTitle(name));
  if (overlap.length === words.length) return { score: 4, via: 'Words in the regulation title' };
  const alias = evidence.parts.get(local);
  if (alias) return { score: 3, via: `Title uses “${alias}”` };

  for (const thing of named) {
    if (index.wide.has(thing)) continue;
    const [key, label] = index.things[thing];
    if ((key.startsWith('usc/') || key.startsWith('law/')) && titled(residual, label)) {
      return { score: 2, via: `Cited authority “${label}”` };
    }
    if (key.startsWith(TOPIC) && (titled(residual, label) || evidence.topics.has(key.slice(TOPIC.length)))) {
      return { score: 2, via: `Federal Register topic “${label}”` };
    }
  }

  // A partial title comes after a complete title, alias, authority or topic.
  if (overlap.some(index.rare)) return { score: overlap.length / words.length, via: `Title matches “${overlap.join(' ')}”` };
}

/** Find regulations using only the published ties and names from the Idea files. */
export async function compoundSearch(text: string): Promise<CompoundAnswer | null> {
  text = withoutCitations(text);
  if (tokens(text).length < 2 || !manifest.ties) return null;
  const index = await loadIndex(manifest.ties);
  const { anchors, targetType, remaining, boilerplate } = understand(text, index);
  if (targetType && targetType !== 'cfr') return null;
  const subject = !anchors.size || remaining.some(({ topic }) => topic !== undefined)
    ? await subjectAnchor(remaining.map(({ word }) => word), index) : undefined;
  const residualWords: string[] = [];
  if (subject) {
    anchors.add(subject.anchor);
    residualWords.push(...subject.rest);
  } else {
    for (const { word, topic } of remaining) {
      // A broad topic such as "privacy" can qualify an agency's titles, never anchor them.
      if (topic === undefined || index.wide.has(topic)) residualWords.push(word);
      else anchors.add(topic);
    }
  }
  const matched = [...anchors];
  if (!matched.length || matched.some((n) => index.wide.has(n))) return null;
  if (!residualWords.length && (boilerplate || (matched.length === 1 &&
    (targetType !== 'cfr' || index.things[matched[0]][0].startsWith(TOPIC))))) return null;

  const paths = matched.map((n) => reachable(index, n)).sort((a, b) => a.size - b.size);
  const candidates = [...paths[0].keys()].filter((part) => paths.every((path) => path.has(part)));
  if (!candidates.length) return null;

  const residual = residualWords.join(' ');
  const words = [...new Set(residualWords)];
  const evidence = await ideaEvidence(residual);
  const ranked = candidates.flatMap((part) => {
    const match = residual ? matches(index, part, residual, words, evidence) : { score: 0, via: undefined };
    if (!match) return [];
    const [local, name] = index.parts[part];
    const offices = [...new Set(paths.map((path) => path.get(part)).filter(Boolean))];
    const via = [match.via, ...offices.map((office) => `Through ${office}`)].filter(Boolean).join(' · ');
    return [{ score: match.score, part: { key: `cfr/${local}`, local, name, via: via || undefined } }];
  });
  if (!ranked.length) return null;

  const named = matched.map((n) => {
    const [key, name] = index.things[n];
    return { key, name };
  });
  return {
    anchors: named, residual,
    parts: ranked.sort((a, b) => b.score - a.score).map(({ part }) => part),
    connectUrl: named.length === 2 ? url.connect(named[0].key, named[1].key) : undefined,
  };
}
