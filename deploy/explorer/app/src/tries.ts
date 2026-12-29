import { abroad, known, listNumber, listsOfAll, manifest, nearest, related, search, titles, type Title } from './data.ts';
import { ideaNamed, secondIdea, type Idea } from './ideas.ts';
import { titled, tokens } from './text.ts';

const MOST = 60;
const LONGEST = 3;
const SMALL = new Set(('a about against all allowed also am an and any anyone are as at be because been before being but by can could cover covers did do does doing down for from get gets give go had has have '
  + 'he her him his how i if illegal in into is it its just keep know law laws legal legally let like make many may me more most much must my need no not of off on one or our out over own '
  + 'please put regulation regulations rule rules she should so some someone something take tell than that the their them then there these they thing things this those to too up us use very '
  + 'want was we were what when where which while who why will with without would you your').split(' '));

/** Whether a search finds at least one English (non-foreign-list) record. */
async function hasEnglishHit(text: string): Promise<boolean> {
  const { all } = await search(text);
  if (!all.length) return false;
  const lists = await listsOfAll();
  return all.some((n) => !abroad(lists[n]));
}

/** The regulations whose title has the words. A longer word that only starts the same does not count: "flu" is not in "fluoride". */
export async function titleRules(text: string, all: number[], lists: Uint8Array): Promise<Title[]> {
  const cfr = listNumber('cfr');
  const found = await titles(all.filter((n) => lists[n] === cfr).slice(0, MOST));
  return found.filter((part) => !part.status && titled(text, part.label));
}

/** The idea that a name leads to, and a second one with regulations when the first has none. Names abroad count only in another script,
 * because "tag" is a word in English before it is a day in German. */
export async function meanings(text: string): Promise<{ idea: Idea | null; second: Idea | null }> {
  const [first, second] = await Promise.all([ideaNamed(text), secondIdea(text)]);
  const idea = first && 'foreign' in first && /^[\p{Script=Latin}\P{L}]*$/u.test(text) ? null : first;
  return { idea, second: idea?.t || second?.k === idea?.k ? null : second };
}

/** How well a search would do: 3 for a subject with regulations or one to try, 2 for a title, 1 for a thing or record with this name.
 * `named` is whether the text is a name that RefSpec knows. */
async function worth(text: string): Promise<{ value: number; named: boolean; civic?: boolean }> {
  const { idea, second } = await meanings(text);
  if (idea?.t || idea?.o || second) return { value: 3, named: true };
  const { exact, all } = await search(text);
  const named = Boolean(idea) || exact.length > 0;
  if (idea?.p || (await titleRules(text, all, await listsOfAll())).length) return { value: 2, named };
  const lists = await listsOfAll();
  return { value: named ? 1 : 0, named, civic: exact.some((n) => ['agencies', 'laws'].includes(manifest.lists[lists[n]].collection)) };
}

/** Whether the text is a sentence and not a name. */
export const asks = (text: string) => {
  const words = tokens(text);
  return words.length > 2 && words.some((word) => SMALL.has(word));
};

/** Other words to search for. Only those that lead to a regulation or, without `rules`, name an agency or a law. No rule for picking one word out of a question
 * held up on questions it was not made for: "feed the deer behind my house" is not about housing. So a question offers only a
 * longer name in it, such as "food stamps". */
export async function tries(text: string, rules: boolean): Promise<string[]> {
  const words = tokens(text).slice(0, 12);
  if (words.length === 1) {
    const [word] = words;
    // A word that leads nowhere may do so in another form, or it may be a misspelling.
    const form = await related(word);
    if (form && (await worth(form)).value > 1) return [form];
    const spell = (await known(word)) ? null : await nearest(word);
    if (!spell || spell === word) return [];
    return (await worth(spell)).value > 1 || (!rules && (await hasEnglishHit(spell))) ? [spell] : [];
  }
  const found: { at: number; to: number; word: string }[] = [];
  const free = (at: number, to: number) => !found.some((f) => at < f.to && f.at < to);
  for (let size = Math.min(LONGEST, words.length - 1); size > 1; size--) {
    const starts = words.map((_, at) => at).filter((at) => at + size <= words.length && !SMALL.has(words[at]) && !SMALL.has(words[at + size - 1]) && free(at, at + size));
    const values = await Promise.all(starts.map((at) => worth(words.slice(at, at + size).join(' '))));
    starts.forEach((at, i) => {
      if (values[i].named && (values[i].value >= 2 || (!rules && values[i].civic)) && free(at, at + size)) found.push({ at, to: at + size, word: words.slice(at, at + size).join(' ') });
    });
  }
  const picked = [...new Set(found.sort((a, b) => a.at - b.at).map(({ word }) => word))].slice(0, 3);
  if (picked.length || rules || tokens(text).length > words.length) return picked;
  // On general /search/, offer a per-word spelling repair when unknown tokens caused a multi-word query to miss.
  const knownWords = await Promise.all(words.map((word) => (SMALL.has(word) ? true : known(word))));
  if (knownWords.every(Boolean)) return [];
  const fixed = await Promise.all(words.map((word, i) => (knownWords[i] ? word : nearest(word))));
  if (!fixed.every(Boolean)) return [];
  const phrase = fixed.join(' ');
  return phrase !== words.join(' ') && (await hasEnglishHit(phrase)) ? [phrase] : [];
}
