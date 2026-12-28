import { useEffect, useState } from 'preact/hooks';
import { listNumber, listsOfAll, manifest, search, titles } from './data.ts';
import { liveSearchRefSpec, SLUG_TO_DDK_DATASET, type LiveSearchHit } from './ddkLive.ts';
import { ideaNamed, shouldShowIdeaFirst } from './ideas.ts';
import { IdeaView } from './idea.tsx';
import { Fits, lineOf } from './question.tsx';
import { Rows, SearchBox, url, useLoad, useTitle, Wait } from './ui.tsx';
import { count, many } from './words.ts';

const STEP = 25;
const CHIPS = 8;

async function find(text: string, only: string) {
  const [found, lists, idea] = await Promise.all([search(text), listsOfAll(), only ? null : ideaNamed(text)]);
  const sizes = new Map<number, number>();
  for (const n of found.all) sizes.set(lists[n], (sizes.get(lists[n]) ?? 0) + 1);
  const wanted = listNumber(only);
  const keep = (n: number) => wanted < 0 || lists[n] === wanted;
  const exact = found.exact.filter(keep);
  const rest = found.all.slice(found.exact.length).filter(keep);
  const exactCollections = exact.map((n) => manifest.lists[lists[n]].collection);
  const preview = await titles([...exact, ...rest].slice(0, 200));
  const staticKeys = new Set(preview.map((t) => `${manifest.lists[t.list].slug}/${t.local}`));
  return { ...found, idea, exact, rest, exactCollections, staticKeys, sizes: [...sizes].sort((a, b) => b[1] - a[1]) };
}

function More({ numbers }: { numbers: number[] }) {
  const [shown, setShown] = useState(STEP);
  const rows = useLoad(() => titles(numbers.slice(0, shown)), [numbers, shown]);
  return (
    <Wait on={rows}>
      {(found) => (
        <>
          <Rows rows={found.map((t) => lineOf(t))} start={1000} key={shown} />
          {numbers.length > shown && <button type="button" class="more" onClick={() => setShown(shown + STEP * 2)}>Show more of {count(numbers.length)}</button>}
        </>
      )}
    </Wait>
  );
}

/** Supplemental live matches fetched asynchronously after static results render instantly. */
function LiveMatches({ q, only, staticKeys, onState }: { q: string; only: string; staticKeys: Set<string>; onState: (hasLive: boolean) => void }) {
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
    liveSearchRefSpec(q, { ...(dataset ? { dataset } : {}), signal: controller.signal }).then((found) => {
      if (!active || controller.signal.aborted) return;
      const filtered = (found ?? []).filter(
        (hit) => (!only || hit.listSlug === only) && !staticKeys.has(hit.key),
      );
      setHits(filtered);
      onState(filtered.length > 0);
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [q, only, staticKeys]);

  if (!hits.length) return null;
  return (
    <>
      <h2>Live catalog matches</h2>
      <Rows rows={hits.map((h) => ({ key: h.key, label: h.label, code: h.code, note: h.snippet ? <small>{h.snippet}</small> : undefined }))} start={12} />
    </>
  );
}

export function Search({ q, only }: { q: string; only: string }) {
  useTitle(q ? `${q}: search` : 'Search');
  const found = useLoad(() => find(q, only), [q, only]);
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
          {({ idea, exact, rest, exactCollections, staticKeys, sizes, suggestion, missing }) => {
            const ideaFirst = shouldShowIdeaFirst(Boolean(idea), exactCollections);
            return (
              <>
                {idea && ideaFirst && (
                  <>
                    <p class="try"><a href="#records">Skip to {many(exact.length + rest.length, 'record')}</a></p>
                    <IdeaView idea={idea} />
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
                {exact.length > 0 && <><h2>Exact {exact.length === 1 ? 'match' : 'matches'}</h2><More numbers={exact} /></>}
                {!list && /\d/.test(q) && !/\s/.test(q) && <Fits value={q} />}
                {rest.length > 0 && <><h2>{exact.length ? 'Also contains' : 'Results for'} “{q}”</h2><p class="quiet">{many(rest.length, 'record')}</p><More numbers={rest} /></>}
                <LiveMatches q={q} only={only} staticKeys={staticKeys} onState={setHasLive} />
                {idea && !ideaFirst && (
                  <>
                    <h2>Also a subject in another list</h2>
                    <IdeaView idea={idea} />
                  </>
                )}
                {!exact.length && !rest.length && !hasLive && (
                  <div class="note stop">
                    <p>No record has every word of “{q}”{missing.length > 0 && `. Nothing here says ${missing.map((w) => `“${w}”`).join(' or ')}`}.</p>
                    {suggestion && <p><a href={url.search(suggestion)}>Search for {suggestion}</a></p>}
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
