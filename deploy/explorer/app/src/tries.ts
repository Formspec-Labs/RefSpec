import { listNumber, listsOfAll, nearest, related, search, titles, type Title } from './data.ts';
import { ideaNamed, secondIdea, type Idea } from './ideas.ts';
import { titled, tokens } from './text.ts';

const MOST = 60;
const LONGEST = 3;
const SMALL = new Set(('a about against all allowed also am an and any anyone are as at be because been before being but by can could cover covers did do does doing down for from get gets give go had has have '
  + 'he her him his how i if illegal in into is it its just keep know law laws legal legally let like make many may me more most much must my need no not of off on one or our out over own '
  + 'please put regulation regulations rule rules she should so some someone something take tell than that the their them then there these they thing things this those to too up us use very '
  + 'want was we were what when where which while who why will with without would you your').split(' '));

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

/** How well a search would do: 3 for a subject with regulations, 2 for a title, 1 for a thing or record with this name. */
async function worth(text: string): Promise<number> {
  const { idea, second } = await meanings(text);
  if (idea?.t || second) return 3;
  const { exact, all } = await search(text);
  if (idea?.p || (await titleRules(text, all, await listsOfAll())).length) return 2;
  return idea || (exact.length && text.includes(' ')) ? 1 : 0;
}

/** Parts of a question to search for instead: the best ones, in order. With `rules`, only those that lead to a regulation. */
export async function tries(text: string, rules: boolean): Promise<string[]> {
  const words = tokens(text).slice(0, 12);
  const least = rules ? 2 : 1;
  const found: { at: number; to: number; word: string; value: number }[] = [];
  for (let size = Math.min(LONGEST, words.length); size; size--) {
    const starts = Array.from({ length: words.length - size + 1 }, (_, at) => at).filter((at) => size < words.length
      && !SMALL.has(words[at]) && !SMALL.has(words[at + size - 1]) && !found.some((f) => at < f.to && f.at < at + size));
    const values = await Promise.all(starts.map((at) => worth(words.slice(at, at + size).join(' '))));
    starts.forEach((at, i) => {
      if (values[i] >= least && !found.some((f) => at < f.to && f.at < at + size)) found.push({ at, to: at + size, word: words.slice(at, at + size).join(' '), value: values[i] });
    });
  }
  // A word that leads nowhere may do so in another form. Only a word alone may be a misspelling.
  for (const [at, word] of words.entries()) {
    if (SMALL.has(word) || found.some((f) => at >= f.at && at < f.to)) continue;
    const typo = words.length === 1 && (await search(word)).missing.length;
    for (const other of [await related(word), typo ? await nearest(word) : null]) {
      const value = other ? await worth(other) : 0;
      if (value < Math.max(2, least)) continue;
      found.push({ at, to: at + 1, word: other!, value });
      break;
    }
  }
  const best = Math.max(...found.map(({ value }) => value));
  return found.filter(({ value }) => value === best).sort((a, b) => a.at - b.at).slice(0, 3).map(({ word }) => word);
}
