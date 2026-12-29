import { browse, CACHE_SIZE, citedRecords, listNumber, manifest, type Row } from './data.ts';
import { englishNames, ideaAt, split, type Idea } from './ideas.ts';

export interface Piece { text: string; idea?: Idea; key?: string; ambiguous?: boolean }

/** One browse page holds the entire Federal Register list. Ambiguous initials stay plain. */
export function agencyMatcher(rows: Row[]) {
  const names = new Map<string, string | null>();
  const add = (name: string, key: string) => names.set(name, names.has(name) && names.get(name) !== key ? null : key);
  for (const [local, label, code] of rows) {
    const key = `agency/${local}`;
    add(label.toLowerCase(), key);
    // These initials mean Army Department and National Shipping Authority in the list.
    if (code && code.length > 2 && code !== 'USA' && code !== 'NSA') add(code, key);
    if (label.endsWith(' Department')) add('department of ' + label.slice(0, -11).toLowerCase(), key);
  }
  // Bound each lookup by the longest agency name. A single Unicode regexp
  // with hundreds of alternatives takes seconds to compile on first use.
  const word = /[\p{L}\p{N}]+/gu;
  const longest = Math.max(0, ...[...names.keys()].map((name) => name.match(word)?.length ?? 0));
  return function* agencies(text: string) {
    const words = [...text.matchAll(word)];
    for (let i = 0; i < words.length; i++) {
      const start = words[i].index;
      for (let j = Math.min(i + longest, words.length) - 1; j >= i; j--) {
        const end = words[j].index + words[j][0].length;
        const name = text.slice(start, end).replace(/[ \t]+/g, ' ');
        const key = names.get(name) ?? names.get(name.toLowerCase());
        if (!key || (name === 'SEC' && /^\.?\s*\d/.test(text.slice(end)))) continue;
        yield { start, end, key };
        i = j;
        break;
      }
    }
  };
}

const MAX_REFERENCES = 32;

export async function readPassage(text: string) {
  const pages = manifest.lists[listNumber('agency')]?.pages ?? [];
  const [find, rows] = await Promise.all([englishNames(), Promise.all(pages.map((_, i) => browse('agency', i)))]);
  const runs = split(text, find, agencyMatcher(rows.flat()));
  // Reserve the English shards. Verify at most 32 distinct references, without
  // downloading a record body for each one. Repetitions cost no extra lookups.
  const references = new Map<string, ReturnType<typeof citedRecords>>();
  const ideas = new Map<number, Promise<Idea>>();
  const blocks = new Set<number>();
  // A numbered Code section or part can try its full key and its parent.
  const room = CACHE_SIZE - manifest.ideas.keyFiles - pages.length - 2 * MAX_REFERENCES;
  let limited = false;
  const pieces = await Promise.all(runs.map(async (run): Promise<Piece> => {
    const { text, key, idea } = run;
    if (run.citation) {
      if (!references.has(text) && references.size < MAX_REFERENCES) references.set(text, citedRecords(text, true));
      const hit = await references.get(text);
      if (!hit) limited = true;
      return { text, key: hit?.key, ambiguous: hit?.ambiguous };
    }
    if (idea === undefined) return { text, key };
    const block = Math.floor(idea / manifest.ideas.perFile);
    if (!blocks.has(block) && blocks.size >= room) {
      limited = true;
      return { text };
    }
    blocks.add(block);
    if (!ideas.has(idea)) ideas.set(idea, ideaAt(idea));
    return { text, idea: await ideas.get(idea) };
  }));
  return { pieces, limited };
}
