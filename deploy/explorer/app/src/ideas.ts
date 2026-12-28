import { bytes, json, manifest, under, type List } from './data.ts';
import { fold, place, tokens } from './text.ts';

/** How a record came to belong to an idea: the heading it starts from, a match, or only its words. */
export type How = '' | 'same' | 'close' | 'words';
export type Member = [list: number, local: string, name: string, how: How];
export type Near = [key: string, name: string];
/** One thing that several lists name. data/ideas.py groups them. */
export interface Idea {
  k: string; n: string; m: Member[];
  /** Its definition, and the list that gives it. */
  d?: [text: string, list: number];
  /** The wider terms that each list files it under. */
  f?: [list: number, terms: string[], how?: 'words'][];
  /** How many regulations are filed under it. */
  r?: number;
  w?: Near[]; v?: Near[]; s?: Near[];
}

const file = (name: string | number) => `${manifest.ideas.at}/${name}`;

async function numberOf(text: string): Promise<number | undefined> {
  const at = place(text);
  return under(at, await bytes(file(`k/${at[0] % manifest.ideas.keyFiles}`)))[0];
}

export async function ideaAt(n: number): Promise<Idea> {
  const { perFile } = manifest.ideas;
  return (await json<Idea[]>(file(Math.floor(n / perFile))))[n % perFile];
}

export async function ideaOf(key: string): Promise<Idea | null> {
  const n = await numberOf(key);
  const idea = n === undefined ? null : await ideaAt(n);
  return idea?.k === key ? idea : null;
}

/** The idea with this name, in English first and then in any other language held. */
export async function ideaNamed(text: string): Promise<Idea | null> {
  const name = fold(text);
  if (!name) return null;
  const n = (await numberOf(`=${name}`)) ?? (await numberOf(`~${name}`));
  return n === undefined ? null : ideaAt(n);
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

export const listOfMember = ([list]: Member): List => manifest.lists[list];
export const inList = (idea: Idea, slug: string) => idea.m.filter((m) => listOfMember(m).slug === slug);

// These words name an idea in some list, but in ordinary writing they rarely mean it.
const COMMON = new Set(`
  about act action activity affect agencies agency age ages air all analysis answer area art ask back bar bars base being board body book both business call can capital case
  cause center chair change changes chapter check cities city class close code company control counter countries country cover current cut data date dates day
  different do does doing down drive drop early effect end even evil eye face fact fall felt figure file first foot force form found front general go
  good ground group hand he head help high history hold home hour idea in interest is issue it large last late law laws leads left leg less letter level
  life light line list live long look low major making man many march mark match matter may mean measure meet member men method might minor minute model
  money month more most mother move must name nation nations need new note notes novel number object office old on one open order other others out over
  page paper part parties party pass people person persons place plan play point policy post power press problem process program project question raise
  rate reason record records relies report require requiring research rest result return right run same saw science second secretary section sentence service
  set shall share she side sign single small source space spot spring standard start state states stay still stop study style subject support system
  table talk test thing things three time title today top track turn two type unit united up us use used using value view walk way week well who will
  word work world worry year
`.split(/\s+/));
const LONGEST = 6;

export interface Run { text: string; idea?: number }

/** Splits a text at the ideas it names. The longest name wins, and none runs past a stop or a line. */
export function split(text: string, find: (folded: string) => number | undefined): Run[] {
  const words = [...text.matchAll(/[\p{L}\p{N}][\p{L}\p{M}\p{N}’'-]*/gu)].map((m) => [m.index, m.index + m[0].length]);
  const runs: Run[] = [];
  let done = 0;
  for (let i = 0; i < words.length; i++) {
    const [start] = words[i];
    for (let size = Math.min(LONGEST, words.length - i); size; size--) {
      const end = words[i + size - 1][1];
      const said = text.slice(start, end);
      const name = fold(said);
      if (/[.,;:!?\n]/.test(said) || name.length < 3 || (size === 1 && COMMON.has(name))) continue;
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

const NAMED_COLLECTIONS = new Set(['agencies', 'laws', 'regulations']);

/** Show exact agency, law, or regulation matches (e.g. DOT) ahead of a foreign-word subject idea (French "dot"). */
export const shouldShowIdeaFirst = (hasIdea: boolean, exactCollections: string[]) =>
  hasIdea && !exactCollections.some((collection) => NAMED_COLLECTIONS.has(collection));

/** Whether two names share a word, so that a rule on eggs comes before one that only mentions them. */
export const shares = (a: string, b: string) => {
  const words = new Set(tokens(fold(a)));
  return tokens(fold(b)).some((w) => words.has(w));
};
