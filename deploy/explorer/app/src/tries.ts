import { abroad, known, listNumber, listsOfAll, nearest, related, search, titles, type Title } from './data.ts';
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

/** How well a search would do: 3 for a subject with regulations or one to try, 2 for a title, 1 for a thing or record with this name. */
async function worth(text: string): Promise<{ value: number; named: boolean }> {
  const { idea, second } = await meanings(text);
  const named = Boolean(idea ?? second);
  if (idea?.t || idea?.o || second) return { value: 3, named };
  const { exact, all } = await search(text);
  if (idea?.p || (await titleRules(text, all, await listsOfAll())).length) return { value: 2, named };
  return { value: idea || (exact.length && text.includes(' ')) ? 1 : 0, named };
}

// Before a thing: "my dog", "on a plane". After "who" or "I" the next word is what someone does, as in "who checks".
const BEFORE = new Set(('a about an and any are at by can could do does for from her his in into is many more much my no of off on or our out over some that the their these this those what with without your').split(' '));
const AFTER = new Set('me my you your us our him his her it its them their the a an this that these those'.split(' '));

/** Parts of a question to search for instead. With `rules`, only those that lead to a regulation. A wrong word is worse than none,
 * so two words side by side stay together: "aids" is not what "hearing aids" are about. */
export async function tries(text: string, rules: boolean): Promise<string[]> {
  const raw = tokens(text);
  const words = raw.slice(0, 12);
  const least = rules ? 2 : 1;
  const small = (at: number) => at < 0 || at >= words.length || SMALL.has(words[at]);
  const found: { at: number; to: number; word: string }[] = [];
  const free = (at: number, to: number) => !found.some((f) => at < f.to && f.at < to);
  for (let size = Math.min(LONGEST, words.length - 1); size > 1; size--) {
    const starts = words.map((_, at) => at).filter((at) => at + size <= words.length && !small(at) && !small(at + size - 1) && free(at, at + size));
    const values = await Promise.all(starts.map((at) => worth(words.slice(at, at + size).join(' '))));
    starts.forEach((at, i) => {
      if (values[i].value >= least && free(at, at + size)) found.push({ at, to: at + size, word: words.slice(at, at + size).join(' ') });
    });
  }
  for (const [at, word] of words.entries()) {
    if (small(at) || !free(at, at + 1)) continue;
    const alone = small(at - 1) && small(at + 1) && (at === 0 || BEFORE.has(words[at - 1]));
    // What someone does, as in "my landlord evict me". It counts only when it isn't also the name of a thing, as "fire" is.
    const done = at > 0 && !small(at - 1) && AFTER.has(words[at + 1]);
    if (!alone && (!done || (await worth(word)).named)) continue;
    // Only a word alone may be a misspelling. A word that leads nowhere may do so in another form.
    const spell = words.length === 1 && !(await known(word)) ? await nearest(word) : null;
    const others = [...(words.length > 1 ? [word] : []), await related(word), spell && spell !== word ? spell : null];
    for (const other of others) {
      if (!other) continue;
      if (!rules && other === spell) {
        if (!(await hasEnglishHit(other)) && (await worth(other)).value < 1) continue;
      } else if ((await worth(other)).value < (other === word ? least : 2)) {
        continue;
      }
      found.push({ at, to: at + 1, word: other });
      break;
    }
  }
  const picked = [...new Set(found.sort((a, b) => a.at - b.at).map(({ word }) => word))].slice(0, 3);
  if (picked.length || rules || words.length < 2 || raw.length > words.length) return picked;
  // On general /search/, offer a per-word spelling repair when unknown tokens caused a multi-word query to miss.
  const knownWords = await Promise.all(words.map((word) => (SMALL.has(word) ? true : known(word))));
  if (knownWords.every(Boolean)) return [];
  const fixed = await Promise.all(words.map((word, i) => (knownWords[i] ? word : nearest(word))));
  if (!fixed.every(Boolean)) return [];
  const phrase = fixed.join(' ');
  return phrase !== words.join(' ') && (await hasEnglishHit(phrase)) ? [phrase] : [];
}
