import { json, manifest } from './data.ts';
import { ideaNamed, secondIdea, type Idea } from './ideas.ts';
import { fold, titled, tokens } from './text.ts';
import { url } from './ui.tsx';

interface TiesData {
  things: [key: string, name: string, code?: string | null][];
  parts: [local: string, name: string, named: number[], spans: number[]][];
  up: [child: number, parent: number][];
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

// Common forms that differ from the register's initials or share them with another agency.
const AGENCY_SHORT: Record<string, string> = {
  'homeland-security-department': 'DHS',
  'defense-department': 'DOD',
  'energy-department': 'DOE',
  'justice-department': 'DOJ',
  'labor-department': 'DOL',
  'transportation-department': 'DOT',
  'agriculture-department': 'USDA',
  'health-and-human-services-department': 'HHS',
  'centers-for-disease-control-and-prevention': 'CDC',
  'centers-for-medicare-medicaid-services': 'CMS',
  'nuclear-regulatory-commission': 'NRC',
  'housing-and-urban-development-department': 'HUD',
  'veterans-affairs-department': 'VA',
  'alcohol-tobacco-firearms-and-explosives-bureau': 'ATF',
  'u-s-customs-and-border-protection': 'CBP',
  'u-s-immigration-and-customs-enforcement': 'ICE',
  'u-s-citizenship-and-immigration-services': 'USCIS',
  'postal-service': 'USPS',
  'personnel-management-office': 'OPM',
  'management-and-budget-office': 'OMB',
};

const TOPIC_SHORT: Record<string, string> = {
  'oil pollution': 'oil spill',
  'occupational safety and health': 'workplace safety',
  'loan program education': 'student loan',
};

function indexTies({ things, parts, up, wide: stops }: TiesData) {
  const names = new Map<string, number>();
  const aliases = new Map<string, number | null>();
  const codes = new Map<string, number>();
  const shortForms = new Map<string, number>();
  const civic = new Uint8Array(things.length);
  const wide = new Set(stops);
  const addAlias = (name: string, n: number) => {
    if (name) aliases.set(name, aliases.has(name) && aliases.get(name) !== n ? null : n);
  };
  things.forEach(([key, name, code], n) => {
    if (key.startsWith('usc/')) return;
    const slug = key.slice(0, key.indexOf('/'));
    if (!CIVIC.has(slug)) return;
    civic[n] = 1;
    const words = fold(name);
    if (!names.has(words)) names.set(words, n);
    if (slug === 'agency') {
      const short = AGENCY_SHORT[key.slice('agency/'.length)];
      if (short) shortForms.set(fold(short), n);
      if (code) codes.set(fold(code), n);
      const initials = tokens(name).filter((w) => !['and', 'of', 'for', 'the'].includes(w)).map((w) => w[0]).join('');
      if (initials.length >= 2) addAlias(initials, n);
      if (words.endsWith(' department')) addAlias(`department of ${words.slice(0, -' department'.length)}`, n);
    }
    if (slug === 'law') addAlias(words.replace(/\s+of (?:18|19|20)\d{2}$/, ''), n);
    if (slug === 'fr-topic' && Object.hasOwn(TOPIC_SHORT, words)) addAlias(TOPIC_SHORT[words], n);
  });

  const children = new Map<number, number[]>();
  for (const [child, parent] of up) {
    if (wide.has(child) || wide.has(parent) || !agency(things[child][0]) || !agency(things[parent][0])) continue;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent)!.push(child);
  }

  const byThing: (number[] | undefined)[] = Array(things.length);
  const partTitles = parts.map(([, name, named, spans], part) => {
    for (const edges of [named, spans]) {
      for (const thing of edges) {
        if (civic[thing] && !wide.has(thing)) (byThing[thing] ??= []).push(part);
      }
    }
    return ` ${name.toLowerCase()} `;
  });

  return { things, parts, wide, children, byThing, partTitles, names, aliases, codes, shortForms };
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

function understand(text: string, { names, aliases, codes, shortForms }: Index) {
  const words = tokens(text);
  const folded = fold(text).split(' ');
  const anchors = new Set<number>();
  let targetType: 'cfr' | 'law' | 'agency' | 'eo' | null = null;
  const residualTokens: string[] = [];
  for (let at = 0; at < words.length;) {
    let matched = false;
    for (let length = Math.min(4, words.length - at); length > 0; length--) {
      const phrase = folded.slice(at, at + length).join(' ');
      const entity = shortForms.get(phrase) ?? codes.get(phrase) ?? names.get(phrase) ?? aliases.get(phrase);
      if (entity == null) continue;
      anchors.add(entity);
      at += length;
      matched = true;
      break;
    }
    if (matched) continue;
    const cue = CUES.get(words[at]);
    if (cue) targetType ??= cue;
    else residualTokens.push(words[at]);
    at++;
  }
  return { anchors: [...anchors], targetType, residual: residualTokens.join(' ') };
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

function ideaEvidence(ideas: (Idea | null)[]) {
  const parts = new Map<string, string>();
  const topics = new Map<string, { label: string; score: number }>();
  for (const idea of ideas) {
    if (!idea) continue;
    for (const [local, , , name] of idea.p ?? []) if (!parts.has(local)) parts.set(local, name);
    for (const [rows, score] of [[idea.t, 2], [idea.o, 1]] as const) {
      for (const [local, name] of rows ?? []) {
        if ((topics.get(local)?.score ?? 0) < score) topics.set(local, { label: name, score });
      }
    }
  }
  return { parts, topics };
}

function matches(index: Index, part: number, residual: string, phrase: string, evidence: ReturnType<typeof ideaEvidence>) {
  const [local, name, named, spans] = index.parts[part];
  if (index.partTitles[part].includes(phrase) || titled(residual, name)) return { score: 4, via: 'Words in the regulation title' };
  const alias = evidence.parts.get(local);
  if (alias) return { score: 3, via: `Title uses “${alias}”` };

  let best: { score: number; via: string } | undefined;
  for (const edges of [named, spans]) {
    for (const thing of edges) {
      if (index.wide.has(thing)) continue;
      const [key, label] = index.things[thing];
      // Student loan forgiveness has no Idea with regulations. The Direct Loan
      // part names the U.S. Code section on loan cancellation for teachers.
      if (edges === named && residual === 'forgiveness' && key === 'usc/20-1087j') {
        return { score: 2, via: `Cited authority “${label}”` };
      }
      if (!key.startsWith('fr-topic/')) continue;
      if (titled(residual, label)) return { score: 2, via: `Federal Register topic “${label}”` };
      const topic = evidence.topics.get(key.slice('fr-topic/'.length));
      if (topic && (!best || topic.score > best.score)) {
        best = { score: topic.score, via: `${topic.score === 1 ? 'Related topic' : 'Federal Register topic'} “${label}”` };
      }
    }
  }
  return best;
}

/** Find regulations using only the published ties and names from the Idea files. */
export async function compoundSearch(text: string): Promise<CompoundAnswer | null> {
  if (tokens(text).length < 2 || !manifest.ties) return null;
  const index = await loadIndex(manifest.ties);
  const { anchors, targetType, residual } = understand(text, index);
  if (!anchors.length || (anchors.length === 1 && !residual && !targetType) || anchors.some((n) => index.wide.has(n))) return null;

  const paths = anchors.map((n) => reachable(index, n)).sort((a, b) => a.size - b.size);
  const candidates = [...paths[0].keys()].filter((part) => paths.every((path) => path.has(part)));
  if (!candidates.length) return null;

  const evidence = ideaEvidence(residual && manifest.ideas
    ? await Promise.all([ideaNamed(residual), secondIdea(residual)])
    : []);
  const phrase = ` ${fold(residual)} `;
  const ranked = candidates.flatMap((part) => {
    const match = residual ? matches(index, part, residual, phrase, evidence) : { score: 0, via: undefined };
    if (!match) return [];
    const [local, name] = index.parts[part];
    const offices = [...new Set(paths.map((path) => path.get(part)).filter(Boolean))];
    const via = [match.via, ...offices.map((office) => `Through ${office}`)].filter(Boolean).join(' · ');
    return [{ score: match.score, part: { key: `cfr/${local}`, local, name, via: via || undefined } }];
  });
  if (!ranked.length) return null;

  const named = anchors.map((n) => {
    const [key, name] = index.things[n];
    return { key, name };
  });
  return {
    anchors: named, residual,
    parts: ranked.sort((a, b) => b.score - a.score).map(({ part }) => part),
    connectUrl: named.length === 2 ? url.connect(named[0].key, named[1].key) : undefined,
  };
}
