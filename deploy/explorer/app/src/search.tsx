import { cloneElement } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { compoundSearch, type CompoundAnswer } from './compound.ts';
import { abroad, additionalHits, listNumber, listsOfAll, manifest, search, titles, type Title } from './data.ts';
import { liveSearchRefSpec, SLUG_TO_DDK_DATASET, type LiveSearchHit } from './ddkLive.ts';
import { ideaNamed, NAMED_COLLECTIONS, shouldShowIdeaFirst } from './ideas.ts';
import { IdeaView, LANGUAGES } from './idea.tsx';
import { Fits, lineOf, Titled, titledRules, Tries } from './question.tsx';
import { rowItem, Rows, SearchBox, url, useLoad, useTitle, Wait } from './ui.tsx';
import { fold, isAppendix } from './text.ts';
import { meanings, tries } from './tries.ts';
import { count, many } from './words.ts';

const STEP = 25;
const LOOKAHEAD = STEP * 4;
const CHIPS = 8;
const CIVIC_CORE = 'civic-core';
const CIVIC_COLLECTIONS = new Set(['agencies', 'laws', 'regulations', 'codes', 'ids']);
const CIVIC_SUBJECT_SLUGS = new Set(['fr-topic', 'fr-thesaurus', 'crs-subject', 'policy-area', 'gao-topic']);
const SUBJECT_COLLECTIONS = new Set(['subjects', 'world']);

export function isCivicList(listIndex: number): boolean {
  const list = manifest.lists[listIndex];
  return Boolean(list && (CIVIC_COLLECTIONS.has(list.collection) || CIVIC_SUBJECT_SLUGS.has(list.slug)));
}

export function splitRecords(exact: number[], rest: number[], lists: Uint8Array) {
  const civic = { exact: [] as number[], rest: [] as number[] };
  const library: number[] = [];
  for (const tier of ['exact', 'rest'] as const) {
    for (const n of tier === 'exact' ? exact : rest) {
      (isCivicList(lists[n]) ? civic[tier] : library).push(n);
    }
  }
  return { civic, library };
}

export function codeForFits(text: string): string | undefined {
  const words = text.trim().split(/\s+/);
  if (words.length === 1) return /\d/.test(words[0]) ? words[0] : undefined;
  return words.map((word) => word.replace(/^[("'“‘\[]+|[)"'”’\],;:!?\.]+$/g, '')).findLast(
    (word) => /\d/.test(word) && /^[\p{L}\p{N}]+(?:[-._/][\p{L}\p{N}]+)*$/u.test(word),
  );
}

async function find(text: string, only: string) {
  const focused = only && only !== CIVIC_CORE;
  const [found, lists, idea] = await Promise.all([search(text), listsOfAll(), focused ? null : ideaNamed(text)]);
  const sizes = new Map<number, number>();
  for (const n of found.all) sizes.set(lists[n], (sizes.get(lists[n]) ?? 0) + 1);
  const wanted = listNumber(only);
  const keep = (n: number) => only === CIVIC_CORE ? isCivicList(lists[n]) : wanted < 0 || lists[n] === wanted;
  // A word can be English and also foreign: "tag" is a day in German. The English records come first.
  const english = (n: number) => !abroad(lists[n]);
  let exact = found.exact.filter(keep);
  let rest = found.all.slice(found.exact.length).filter(keep);
  if (exact.some(english)) exact = [...exact.filter(english), ...exact.filter((n) => !english(n))];
  else if (rest.some(english)) [exact, rest] = [[], [...rest.filter(english), ...exact, ...rest.filter((n) => !english(n))]];
  const exactCollections = exact.map((n) => manifest.lists[lists[n]].collection);
  const [rules, suggestions, compound] = await Promise.all([
    focused ? null : meanings(text).then((own) => titledRules(text, found.all.filter(keep), lists, own.idea, own.second)),
    found.all.every((n) => abroad(lists[n])) ? tries(text, false) : undefined,
    !focused && (!found.exact.length || found.all.length === found.exact.length)
      ? compoundSearch(text).catch(() => null) : null,
  ]);
  const sections = only ? null : splitRecords(exact, rest, lists);
  return { ...found, words: suggestions ?? [], rules, idea, compound, exact, rest, exactCollections, sections, sizes: [...sizes].sort((a, b) => b[1] - a[1]) };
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

/** Keep the first row in search order and retain each record's own address. */
export async function subjectWindow(numbers: number[], offset: number): Promise<Title[][]> {
  const rows = await titles(numbers.slice(offset, offset + LOOKAHEAD));
  const groups = new Map<string, Title[]>();
  for (const row of rows) {
    const label = fold(row.label);
    if (!label || !SUBJECT_COLLECTIONS.has(manifest.lists[row.list].collection)) continue;
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label)!.push(row);
  }
  const shared = new Set([...groups].filter(([, group]) => group.some((row) => row.list !== group[0].list)).map(([label]) => label));
  return rows.flatMap((row) => {
    const label = fold(row.label);
    if (!shared.has(label) || !SUBJECT_COLLECTIONS.has(manifest.lists[row.list].collection)) return [[row]];
    const group = groups.get(label)!;
    return group[0] === row ? [group] : [];
  });
}

function SubjectPage({ numbers, offset, next }: { numbers: number[]; offset: number; next?: () => void }) {
  const [shown, setShown] = useState(STEP);
  const rows = useLoad(() => subjectWindow(numbers, offset), [numbers, offset]);
  return (
    <Wait on={rows}>
      {(groups) => (
        <>
          <ul class="rows">
            {groups.slice(0, shown).map(([first, ...others]) => {
              const lead = rowItem(lineOf(first));
              if (!others.length) return lead;
              const lists = new Set(others.filter((row) => row.list !== first.list).map((row) => row.list));
              return cloneElement(lead, {}, lead.props.children,
                <details>
                  <summary>Also in {many(lists.size, 'other subject list')}</summary>
                  <ul class="rows">{others.map((row) => rowItem(lineOf(row)))}</ul>
                </details>,
              );
            })}
          </ul>
          {shown < groups.length
            ? <button type="button" class="more" onClick={() => setShown(shown + STEP)}>Show more of {count(numbers.length)}</button>
            : next && <button type="button" class="more" onClick={next}>Show more of {count(numbers.length)}</button>}
        </>
      )}
    </Wait>
  );
}

function GroupedMore({ numbers }: { numbers: number[] }) {
  const [windows, setWindows] = useState(1);
  return <>{Array.from({ length: windows }, (_, i) => <SubjectPage key={i} numbers={numbers} offset={i * LOOKAHEAD}
    next={i === windows - 1 && windows * LOOKAHEAD < numbers.length ? () => setWindows(windows + 1) : undefined} />)}</>;
}

function RecordMatches({ exact, rest, q, inside = false }: { exact: number[]; rest: number[]; q: string; inside?: boolean }) {
  const Heading = inside ? 'h3' : 'h2';
  return (
    <>
      {exact.length > 0 && <>{isAppendix(q)
        ? <><Heading>U.S. Code title</Heading><p class="quiet">This edition has no separate appendix records.</p></>
        : <Heading>Exact {exact.length === 1 ? 'match' : 'matches'}</Heading>}<More numbers={exact} /></>}
      {rest.length > 0 && <><Heading>{exact.length ? 'Also contains' : 'Results for'} “{q}”</Heading><p class="quiet">{many(rest.length, 'record')}</p><More numbers={rest} /></>}
    </>
  );
}

function CompoundCard({ answer }: { answer: CompoundAnswer }) {
  const { anchors, parts, residual, connectUrl } = answer;
  return (
    <section class="note">
      <h2>{anchors.length > 1 ? 'Regulations connecting ' : 'Regulations linked to '}{anchors.map(({ key, name }, i) => (
        <span key={key}>{i > 0 && (i === anchors.length - 1 ? ' and ' : ', ')}<a href={url.record(key)}>{name}</a></span>
      ))}</h2>
      <p>Based on the Explorer’s published regulation links.{residual && <> See what matched “{residual}” under each regulation.</>}</p>
      <Rows rows={parts.map(({ key, local, name, via }) => ({ key, label: name, code: local.replace('-', ' CFR '), note: via && <small>{via}</small> }))} start={5} />
      {connectUrl && <p><a href={connectUrl}>Open in Connect →</a></p>}
    </section>
  );
}

/** Supplemental live matches fetched asynchronously after static results render instantly. */
function LiveMatches({ q, only, all, onState }: { q: string; only: string; all: number[]; onState: (hasLive: boolean) => void }) {
  const [hits, setHits] = useState<LiveSearchHit[]>([]);
  useEffect(() => {
    const civic = only === CIVIC_CORE;
    const dataset = only && !civic ? SLUG_TO_DDK_DATASET[only] : undefined;
    if (!q || (only && !civic && !dataset)) {
      setHits([]);
      onState(false);
      return;
    }
    const controller = new AbortController();
    let active = true;
    liveSearchRefSpec(q, { dataset, signal: controller.signal }).then(async (found) => {
      if (!active) return;
      const live = (found ?? []).filter((hit) => civic ? isCivicList(listNumber(hit.listSlug)) : !only || hit.listSlug === only);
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

export function Search({ q, only }: { q: string; only: string }) {
  useTitle(q ? `${q}: search` : 'Search');
  const found = useLoad(() => find(q, only), [q, only]);
  const [hasLive, setHasLive] = useState(false);
  useEffect(() => {
    setHasLive(false);
  }, [q, only]);
  const list = manifest.lists[listNumber(only)];
  const scope = only === CIVIC_CORE;
  const code = !list && codeForFits(q);
  return (
    <>
      <h1>{list ? `Search ${list.name}` : 'Search'}</h1>
      <SearchBox value={q} label="Name, code or subject" list={list || scope ? only : ''} />
      {q && (
        <Wait on={found}>
          {({ idea, compound, exact, rest, exactCollections, all, sections, sizes, rules, words, missing }) => {
            const ideaFirst = shouldShowIdeaFirst(Boolean(idea), exactCollections, idea?.foreign);
            const language = LANGUAGES.find(([slug]) => slug === idea?.foreign)?.[1];
            // Regulations come first, except when the search names an agency, a law or a regulation.
            const named = exactCollections.some((collection) => NAMED_COLLECTIONS.has(collection));
            // A word is not absent when a longer form of it finds something.
            const absent = missing.filter((word) => !words.includes(word));
            return (
              <>
                {all.length > 0 && words.length > 0 && <p class="note">Only names in other languages match “{q}”. <Tries tries={words} /></p>}
                {rules && !named && <Titled q={q} {...rules} start={4} />}
                {idea && ideaFirst && (
                  <>
                    <p class="try"><a href="#records">Skip to {many(exact.length + rest.length, 'record')}</a></p>
                    <IdeaView idea={idea} />
                    <h2 id="records">Every record for “{q}”</h2>
                  </>
                )}
                <nav class="tags" aria-label="Search scope">
                  <a class="tag" href={url.search(q)} aria-current={list || scope ? undefined : 'true'}>All {manifest.lists.length} lists</a>
                  <a class="tag" href={url.search(q, CIVIC_CORE)} aria-current={scope ? 'true' : undefined}>U.S. Civic Core</a>
                  {sizes.filter(([n], i) => i < CHIPS || manifest.lists[n] === list).map(([n, size]) => (
                    <a key={n} class="tag" href={url.search(q, manifest.lists[n].slug)} aria-current={manifest.lists[n] === list ? 'true' : undefined}>{manifest.lists[n].name} <span class="quiet">{count(size)}</span></a>
                  ))}
                </nav>
                {compound && <CompoundCard key={q} answer={compound} />}
                {sections?.library.length
                  ? <>
                    {sections.civic.exact.length + sections.civic.rest.length > 0 && (
                      <section>
                        <h2>U.S. government &amp; civic records</h2>
                        <RecordMatches q={q} {...sections.civic} inside />
                      </section>
                    )}
                    <section>
                      <h2>Library &amp; subject vocabularies</h2>
                      <GroupedMore key={q} numbers={sections.library} />
                    </section>
                  </>
                  : <RecordMatches key={JSON.stringify([q, only])} q={q} exact={exact} rest={rest} />}
                {code && <Fits value={code} />}
                <LiveMatches key={JSON.stringify([q, only])} q={q} only={only} all={all} onState={setHasLive} />
                {idea && !ideaFirst && (
                  <>
                    <h2>{idea.foreign ? <span class="badge">{language ?? 'Other language'} match for “{q}”</span> : 'Also a subject in another list'}</h2>
                    <IdeaView idea={idea} />
                  </>
                )}
                {!exact.length && !rest.length && !hasLive && (
                  <div class="note stop">
                    <p>No record has every word of “{q}”{absent.length > 0 && `. Nothing here says ${absent.map((w) => `“${w}”`).join(' or ')}`}.</p>
                    {words.length > 0 && <p><Tries tries={words} /></p>}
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
