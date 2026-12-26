import { useState } from 'preact/hooks';
import { listNumber, listsOfAll, manifest, search, titles } from './data.ts';
import { Fits, lineOf } from './question.tsx';
import { Rows, SearchBox, url, useLoad, useTitle, Wait } from './ui.tsx';
import { count, many } from './words.ts';

const STEP = 25;
const CHIPS = 8;

async function find(text: string, only: string) {
  const [found, lists] = await Promise.all([search(text), listsOfAll()]);
  const sizes = new Map<number, number>();
  for (const n of found.all) sizes.set(lists[n], (sizes.get(lists[n]) ?? 0) + 1);
  const wanted = listNumber(only);
  const keep = (n: number) => wanted < 0 || lists[n] === wanted;
  const exact = found.exact.filter(keep);
  return { ...found, exact, rest: found.all.slice(found.exact.length).filter(keep), sizes: [...sizes].sort((a, b) => b[1] - a[1]) };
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

export function Search({ q, only }: { q: string; only: string }) {
  useTitle(q ? `${q}: search` : 'Search');
  const found = useLoad(() => find(q, only), [q, only]);
  const list = manifest.lists[listNumber(only)];
  return (
    <>
      <h1>{list ? `Search ${list.name}` : 'Search'}</h1>
      <SearchBox value={q} label="Name, code or subject" list={list && only} />
      {q && (
        <Wait on={found}>
          {({ exact, rest, sizes, suggestion, missing }) => (
            <>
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
              {!exact.length && !rest.length && (
                <div class="note stop">
                  <p>No record has every word of “{q}”{missing.length > 0 && `. Nothing here says ${missing.map((w) => `“${w}”`).join(' or ')}`}.</p>
                  {suggestion && <p><a href={url.search(suggestion)}>Search for {suggestion}</a></p>}
                  {list && <p><a href={url.search(q)}>Search every list</a></p>}
                </div>
              )}
            </>
          )}
        </Wait>
      )}
    </>
  );
}
