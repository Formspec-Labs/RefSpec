import { useEffect, useState } from 'preact/hooks';
import { abroad, additionalHits, listNumber, listsOfAll, manifest, record, search, titles, type Title } from './data.ts';
import { liveSearchRefSpec, SLUG_TO_DDK_DATASET, type LiveSearchHit } from './ddkLive.ts';
import { ideaNamed, NAMED_COLLECTIONS, shouldShowIdeaFirst } from './ideas.ts';
import { IdeaView, LANGUAGES } from './idea.tsx';
import { calledLine, Fits, lineOf, OneThing, Titled, titledRules, Tries } from './question.tsx';
import { Rows, SearchBox, url, useLoad, useTitle, Wait, type Line } from './ui.tsx';
import { isAppendix } from './text.ts';
import { asks, meanings, tries } from './tries.ts';
import { capital, count, many } from './words.ts';

const STEP = 25;
const CHIPS = 8;

async function find(text: string, only: string, rule: string) {
  const [found, lists, idea, from] = await Promise.all([search(text), listsOfAll(), only ? null : ideaNamed(text), rule ? record(`cfr/${rule}`) : null]);
  const sizes = new Map<number, number>();
  for (const n of found.all) sizes.set(lists[n], (sizes.get(lists[n]) ?? 0) + 1);
  const wanted = listNumber(only);
  const keep = (n: number) => wanted < 0 || lists[n] === wanted;
  // A word can be English and also foreign: "tag" is a day in German. The English records come first.
  const english = (n: number) => !abroad(lists[n]);
  let exact = found.exact.filter(keep);
  let rest = found.all.slice(found.exact.length).filter(keep);
  if (exact.some(english)) exact = [...exact.filter(english), ...exact.filter((n) => !english(n))];
  else if (rest.some(english)) [exact, rest] = [[], [...rest.filter(english), ...exact, ...rest.filter((n) => !english(n))]];
  const exactCollections = exact.map((n) => manifest.lists[lists[n]].collection);
  const own = await meanings(text);
  const rules = only ? null : await titledRules(text, found.all, lists, own.idea, own.second);
  // The house links here with its own rule, which comes first and once.
  if (rules && from) {
    rules.said = rules.said.filter(({ local }) => local !== rule);
    rules.renamed = rules.renamed.filter(([part]) => part !== rule);
  }
  const words = found.all.every((n) => abroad(lists[n])) ? await tries(text, false) : [];
  return { ...found, from, words, rules, idea, exact, rest, exactCollections, sizes: [...sizes].sort((a, b) => b[1] - a[1]) };
}

function More({ numbers, line = lineOf }: { numbers: number[]; line?: (title: Title) => Line }) {
  const [shown, setShown] = useState(STEP);
  const rows = useLoad(() => titles(numbers.slice(0, shown)), [numbers, shown]);
  return (
    <Wait on={rows}>
      {(found) => (
        <>
          <Rows rows={found.map((t) => line(t))} start={1000} key={shown} />
          {numbers.length > shown && <button type="button" class="more" onClick={() => setShown(shown + STEP * 2)}>Show more of {count(numbers.length)}</button>}
        </>
      )}
    </Wait>
  );
}

/** Supplemental live matches fetched asynchronously after static results render instantly. */
function LiveMatches({ q, only, all, onState }: { q: string; only: string; all: number[]; onState: (hasLive: boolean) => void }) {
  const [hits, setHits] = useState<LiveSearchHit[]>([]);
  useEffect(() => {
    const dataset = only ? SLUG_TO_DDK_DATASET[only] : undefined;
    if (!q || (only && !dataset)) {
      setHits([]);
      onState(false);
      return;
    }
    const controller = new AbortController();
    let active = true;
    liveSearchRefSpec(q, { dataset, signal: controller.signal }).then(async (found) => {
      if (!active) return;
      const live = (found ?? []).filter((hit) => !only || hit.listSlug === only);
      const filtered = await additionalHits(live, all);
      if (!active) return;
      setHits(filtered);
      onState(filtered.length > 0);
    }).catch(() => { if (active) onState(false); });
    return () => {
      active = false;
      controller.abort();
    };
  }, [q, only, all]);

  if (!hits.length) return null;
  return (
    <>
      <h2>Live catalog matches</h2>
      <Rows rows={hits.map((h) => ({ key: h.key, label: h.label, code: h.code, note: h.snippet ? <small>{h.snippet}</small> : undefined }))} start={12} />
    </>
  );
}

export function Search({ q, only, rule = '' }: { q: string; only: string; rule?: string }) {
  useTitle(q ? `${q}: search` : 'Search');
  const found = useLoad(() => find(q, only, rule), [q, only, rule]);
  const [hasLive, setHasLive] = useState(false);
  useEffect(() => {
    setHasLive(false);
  }, [q, only]);
  const list = manifest.lists[listNumber(only)];
  return (
    <>
      <h1>{list ? `Search ${list.name}` : 'Search'}</h1>
      <SearchBox value={q} label="Name, code or subject" list={list && only} />
      {q && (
        <Wait on={found}>
          {({ idea, from, exact, rest, exactCollections, all, sizes, rules, words, missing }) => {
            const ideaFirst = shouldShowIdeaFirst(Boolean(idea), exactCollections, idea?.foreign);
            const language = LANGUAGES.find(([slug]) => slug === idea?.foreign)?.[1];
            // Regulations come first, except when the search names an agency, a law or a regulation.
            const named = exactCollections.some((collection) => NAMED_COLLECTIONS.has(collection));
            // A word is not absent when a longer form of it finds something.
            const absent = missing.filter((word) => !words.includes(word));
            return (
              <>
                {all.length > 0 && words.length > 0 && <p class="note">Only names in other languages match “{q}”. <Tries tries={words} /></p>}
                {from && <><h2>The regulation you came from</h2><Rows rows={[{ key: `cfr/${rule}`, label: capital(from.n), code: from.c }]} /></>}
                {rules && !named && <Titled q={q} {...rules} start={4} />}
                {idea && ideaFirst && (
                  <>
                    <p class="try"><a href="#records">Skip to {many(exact.length + rest.length, 'record')}</a></p>
                    <IdeaView idea={idea} q={q} />
                    <h2 id="records">Every record for “{q}”</h2>
                  </>
                )}
                {sizes.length > 1 && (
                  <nav class="tags" aria-label="Show one list">
                    <a class="tag" href={url.search(q)} aria-current={list ? undefined : 'true'}>Every list</a>
                    {sizes.filter(([n], i) => i < CHIPS || manifest.lists[n] === list).map(([n, size]) => (
                      <a class="tag" href={url.search(q, manifest.lists[n].slug)} aria-current={manifest.lists[n] === list ? 'true' : undefined}>{manifest.lists[n].name} <span class="quiet">{count(size)}</span></a>
                    ))}
                  </nav>
                )}
                {exact.length > 0 && <>{isAppendix(q)
                  ? <><h2>U.S. Code title</h2><p class="quiet">This edition has no separate appendix records.</p></>
                  : <h2>Exact {exact.length === 1 ? 'match' : 'matches'}</h2>}<More numbers={exact} line={(t) => calledLine(t, q)} /></>}
                {!list && /\d/.test(q) && !/\s/.test(q) && <Fits value={q} />}
                {rest.length > 0 && <><h2>{exact.length ? 'Also contains' : 'Results for'} “{q}”</h2><p class="quiet">{many(rest.length, 'record')}</p><More numbers={rest} /></>}
                <LiveMatches key={JSON.stringify([q, only])} q={q} only={only} all={all} onState={setHasLive} />
                {idea && !ideaFirst && (
                  <>
                    <h2>{idea.foreign ? <span class="badge">{language ?? 'Other language'} match for “{q}”</span> : 'Also a subject in another list'}</h2>
                    <IdeaView idea={idea} />
                  </>
                )}
                {!exact.length && !rest.length && !hasLive && (
                  <div class="note stop">
                    <p>{list ? `Nothing in this list says “${q}”` : absent.length ? `Nothing here says ${absent.map((w) => `“${w}”`).join(' or ')}` : `No record has every word of “${q}”`}.</p>
                    {(words.length > 0 || asks(q)) && <p>{words.length ? <Tries tries={words} /> : <OneThing />}</p>}
                    {list && <p><a href={url.search(q)}>Search every list</a></p>}
                  </div>
                )}
              </>
            );
          }}
        </Wait>
      )}
    </>
  );
}
