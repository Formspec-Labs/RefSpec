import { cloneElement } from 'preact';
import { useEffect, useMemo, useState } from 'preact/hooks';
import { compoundSearch, type CompoundAnswer } from './compound.ts';
import { abroad, additionalHits, fits, listNumber, listsOfAll, manifest, record, search, titles, type Title } from './data.ts';
import { ddkTargetForSlug, liveSearchForList, type LiveSearchHit } from './ddkLive.ts';
import { thingIn } from './house.tsx';
import { ideaNamed, NAMED_COLLECTIONS, otherTopics, shouldShowIdeaFirst } from './ideas.ts';
import { IdeaView, LANGUAGES } from './idea.tsx';
import { calledLine, FromHouse, lineOf, OneThing, subjectLines, subjectsOf, Titled, titledRules, Tries } from './question.tsx';
import { rowItem, Rows, SearchBox, url, useLoad, useTitle, Wait, type Line } from './ui.tsx';
import { drainColdShardBytes, newSearchId, trackClientError, trackDataPerf, trackResultClick, trackSearch } from './telemetry.ts';
import { citation, citationsIn, fold, isAppendix } from './text.ts';
import { asks, meanings, tries } from './tries.ts';
import { capital, count, many } from './words.ts';

const STEP = 25;
const LOOKAHEAD = STEP * 4;
const CHIPS = 8;
const CIVIC_CORE = 'civic-core';
const CIVIC_COLLECTIONS = new Set(['agencies', 'laws', 'regulations', 'codes', 'ids']);
const CIVIC_SUBJECT_SLUGS = new Set(['fr-topic', 'fr-thesaurus', 'crs-subject', 'policy-area', 'gao-topic']);
const SUBJECT_COLLECTIONS = new Set(['subjects', 'world']);
const scopeFor = (only: string) => only === CIVIC_CORE || listNumber(only) >= 0 ? only : '';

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
  const words = text.trim().split(/\s+/).map((word) => word.replace(/^[("'“‘\[]+|[)"'”’\],;:!?\.]+$/g, ''));
  if (words.length === 1) return /\d/.test(words[0]) ? words[0] : undefined;
  if (!citationsIn(text).next().done || citation(words.join(' ')).length) return undefined;
  return words.findLast(
    (word) => /\d/.test(word) && !/^\d{1,4}$/.test(word) && /^[\p{L}\p{N}]+(?:[-._/][\p{L}\p{N}]+)*$/u.test(word),
  );
}

export async function find(text: string, only: string, rule = '') {
  only = scopeFor(only);
  const focused = only && only !== CIVIC_CORE;
  const [found, lists, idea, from] = await Promise.all([
    search(text), listsOfAll(), focused ? null : ideaNamed(text), rule ? record(`cfr/${rule}`) : null,
  ]);
  const sizes = new Map<number, number>();
  for (const n of found.all) sizes.set(lists[n], (sizes.get(lists[n]) ?? 0) + 1);
  const wanted = listNumber(only);
  const keep = (n: number) => only === CIVIC_CORE ? isCivicList(lists[n]) : wanted < 0 || lists[n] === wanted;
  const inScope = found.all.filter(keep);
  const english = (n: number) => !abroad(lists[n]);
  let exact = found.exact.filter(keep);
  let rest = found.all.slice(found.exact.length).filter(keep);
  const [rows, rules, suggestions] = await Promise.all([
    exact.length > 1 ? titles(exact) : [],
    focused ? null : meanings(text).then(async ({ idea, second }) => ({ ...await titledRules(text, inScope, lists, idea, second), subjects: subjectsOf(idea, second), others: idea ? otherTopics(idea) : [] })),
    inScope.every((n) => !english(n)) ? tries(text, false) : undefined,
  ]);
  // Active records come first. Within each status, English comes before other languages.
  if (rows.length) {
    const tiers: number[][] = [[], [], [], []];
    rows.forEach(({ status }, i) => tiers[2 * Number(Boolean(status)) + Number(!english(exact[i]))].push(exact[i]));
    exact = tiers.flat();
  }
  if (!exact.some(english) && rest.some(english)) {
    [exact, rest] = [[], [...rest.filter(english), ...exact, ...rest.filter((n) => !english(n))]];
  }
  const exactCollections = exact.map((n) => manifest.lists[lists[n]].collection);
  // The house links here with its own rule, which comes first and once.
  if (rules && from) {
    rules.said = rules.said.filter(({ local }) => local !== rule);
    rules.renamed = rules.renamed.filter(([part]) => part !== rule);
  }
  const sections = only ? null : splitRecords(exact, rest, lists);
  const checkCompound = !focused && (!found.exact.length || found.all.length === found.exact.length || !citationsIn(text).next().done);
  return { ...found, only, inScope, words: suggestions ?? [], rules, idea, from, checkCompound, exact, rest, exactCollections, sections, sizes: [...sizes].sort((a, b) => b[1] - a[1]) };
}

function More({ numbers, line = lineOf }: { numbers: number[]; line?: (title: Title) => Line }) {
  const [shown, setShown] = useState(STEP);
  const rows = useLoad(() => titles(numbers.slice(0, shown)), [numbers, shown]);
  return (
    <Wait on={rows}>
      {(found) => (
        <>
          <Rows rows={found.map((t) => line(t))} start={1000} key={shown} resultKind="record" />
          {numbers.length > shown && <button type="button" class="more" onClick={() => setShown(shown + STEP * 2)}>Show more of {count(numbers.length)}</button>}
        </>
      )}
    </Wait>
  );
}

type SubjectRow = Title & { number: number };

/** Keep the first row in search order and retain each record's own address and number. */
export async function subjectWindow(numbers: number[], offset: number): Promise<SubjectRow[][]> {
  const window = numbers.slice(offset, offset + LOOKAHEAD);
  const rows = (await titles(window)).map((title, i) => ({ ...title, number: window[i] }));
  const groups = new Map<string, SubjectRow[]>();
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

function SubjectPage({ numbers, offset, exact, q, next }: {
  numbers: number[]; offset: number; exact: Set<number>; q: string; next?: () => void;
}) {
  const [shown, setShown] = useState(STEP);
  const rows = useLoad(() => subjectWindow(numbers, offset), [numbers, offset]);
  const item = (row: SubjectRow, rank: number) => {
    const line = exact.has(row.number) ? calledLine(row, q) : lineOf(row);
    return rowItem({
      ...line,
      onPick: () => trackResultClick({
        item_id: line.key,
        result_kind: line.key.split('/')[0] || 'subject',
        rank,
      }),
    });
  };
  return (
    <Wait on={rows}>
      {(groups) => (
        <>
          <ul class="rows">
            {groups.slice(0, shown).map(([first, ...others], i) => {
              const rank = offset + i + 1;
              const lead = item(first, rank);
              if (!others.length) return lead;
              return cloneElement(lead, {}, lead.props.children,
                <details key="related-records">
                  <summary>Show {many(others.length, 'more record')} for “{first.label}”</summary>
                  <ul class="rows">{others.map((other) => item(other, rank))}</ul>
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

function GroupedMore({ numbers, exact, q }: { numbers: number[]; exact: number[]; q: string }) {
  const [windows, setWindows] = useState(1);
  const exactNumbers = useMemo(() => new Set(exact), [exact]);
  return <>{Array.from({ length: windows }, (_, i) => <SubjectPage key={i} numbers={numbers} offset={i * LOOKAHEAD} exact={exactNumbers} q={q}
    next={i === windows - 1 && windows * LOOKAHEAD < numbers.length ? () => setWindows(windows + 1) : undefined} />)}</>;
}

function RecordMatches({ exact, rest, q, inside = false }: { exact: number[]; rest: number[]; q: string; inside?: boolean }) {
  const Heading = inside ? 'h3' : 'h2';
  return (
    <>
      {exact.length > 0 && <>{isAppendix(q)
        ? <><Heading>U.S. Code title</Heading><p class="quiet">This edition has no separate appendix records.</p></>
        : <Heading>Exact {exact.length === 1 ? 'match' : 'matches'}</Heading>}<More numbers={exact} line={(title) => calledLine(title, q)} /></>}
      {rest.length > 0 && <><Heading>{exact.length ? 'Other results for' : 'Results for'} “{q}”</Heading><p class="quiet">{many(rest.length, 'record')}</p><More numbers={rest} /></>}
    </>
  );
}

function CompoundCard({ answer }: { answer: CompoundAnswer }) {
  const { anchors, parts, residual, connectUrl } = answer;
  const authorities = anchors.filter(({ key }) => key.startsWith('law/') || key.startsWith('eo/'));
  return (
    <section class="note">
      <h2>{anchors.length > 1 ? 'Regulations connecting ' : 'Regulations linked to '}{anchors.map(({ key, name }, i) => (
        <span key={key}>{i > 0 && (i === anchors.length - 1 ? ' and ' : ', ')}<a href={url.record(key)}>{name}</a></span>
      ))}</h2>
      <p>{authorities.length
        ? <>These regulations cite {authorities.length === 1 ? 'it' : 'them'} by name. Other regulations may cite related U.S. Code sections.</>
        : 'Based on the Explorer’s published regulation links.'}
        {residual && <> See what matched “{residual}” under each regulation.</>}</p>
      <Rows rows={parts.map(({ key, local, name, via }) => ({ key, label: name, code: local.replace('-', ' CFR '), note: via && <small>{via}</small> }))} start={5} resultKind="compound" />
      {connectUrl && <p><a href={connectUrl} onClick={() => trackResultClick({
        item_id: anchors.map(({ key }) => key).join('+').slice(0, 96),
        result_kind: 'connect',
        rank: 1,
      })}>Open in Connect →</a></p>}
    </section>
  );
}

function Fits({ value }: { value: string }) {
  const found = useLoad(() => fits(value), [value]);
  return <Wait on={found}>{(matches) => {
    const listed = matches.filter(({ exact }) => exact);
    const shaped = matches.filter(({ exact, loose }) => !exact && !loose);
    const row = ({ definition: [local, label, , examples] }: (typeof matches)[number]) => ({
      key: `id/${local}`, label, note: examples.length > 0 && <small>Such as {examples.slice(0, 2).join(' or ')}</small>,
    });
    return <>
      {listed.length > 0 && <><h2>{value} is a listed example of {many(listed.length, 'kind')} of ID</h2><Rows rows={listed.map(row)} resultKind="id" /></>}
      {shaped.length > 0 && <>
        <h2>{value} {listed.length ? 'also ' : ''}fits the format of {many(shaped.length, 'kind')} of ID</h2>
        <p class="quiet">Matching a format does not prove what it is.</p>
        <Rows rows={shaped.map(row)} start={5} resultKind="id" />
      </>}
    </>;
  }}</Wait>;
}

/** Supplemental live matches fetched asynchronously after static results render instantly. */
function LiveMatches({ q, only, all, onState }: { q: string; only: string; all: number[]; onState: (hasLive: boolean) => void }) {
  const [hits, setHits] = useState<LiveSearchHit[]>([]);
  useEffect(() => {
    const civic = only === CIVIC_CORE;
    const target = only && !civic ? ddkTargetForSlug(only) : null;
    if (!q || q.trim().length < 2 || (only && !civic && !target)) {
      setHits([]);
      onState(false);
      return;
    }
    const controller = new AbortController();
    let active = true;
    const started = performance.now();
    const filters = only ? `list=${only}` : '';
    liveSearchForList(q, only, { signal: controller.signal }).then(async (found) => {
      if (!active || controller.signal.aborted) return;
      const latency_ms = Math.round(performance.now() - started);
      if (found === null) {
        onState(false);
        trackClientError({
          surface: 'search',
          route_template: '/search/',
          engine_path: 'ddk-search',
          status: 'live_failed',
          filters,
          latency_ms,
        });
        return;
      }
      const live = found.filter((hit) => civic ? isCivicList(listNumber(hit.listSlug)) : !only || hit.listSlug === only);
      const filtered = await additionalHits(live, all);
      if (!active || controller.signal.aborted) return;
      setHits(filtered);
      onState(filtered.length > 0);
      trackDataPerf({
        surface: 'search',
        route_template: '/search/',
        engine_path: 'ddk-search',
        status: filtered.length > 0 ? 'ok' : 'zero',
        filters,
        latency_ms,
      });
    }).catch((err: unknown) => {
      if (!active || controller.signal.aborted) return;
      onState(false);
      const name = (err as { name?: unknown } | null)?.name;
      trackClientError({
        surface: 'search',
        route_template: '/search/',
        engine_path: 'ddk-search',
        status: typeof name === 'string' && name ? name : 'Error',
        filters,
        latency_ms: Math.round(performance.now() - started),
      });
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [q, only, all]);

  const visible = hits.filter((hit) => only === CIVIC_CORE ? isCivicList(listNumber(hit.listSlug)) : !only || hit.listSlug === only);
  if (!visible.length) return null;
  return (
    <>
      <h2>Live catalog matches</h2>
      <Rows rows={visible.map((h) => ({ key: h.key, label: h.label, code: h.code, note: h.snippet ? <small>{h.snippet}</small> : undefined }))} start={12} resultKind="live" enginePath="ddk-search" />
    </>
  );
}

type Found = Awaited<ReturnType<typeof find>>;

export function SearchContents({ q, found, compound, hasLive, onLive }: {
  q: string; found: Found; compound: CompoundAnswer | null; hasLive: boolean; onLive: (hasLive: boolean) => void;
}) {
  const { only, idea, from, exact, rest, exactCollections, all, inScope, sections, sizes, rules, words, missing, corrected, partial } = found;
  const list = manifest.lists[listNumber(only)];
  const scope = only === CIVIC_CORE;
  const code = !list && codeForFits(q);
  const civicMatches = sections ? sections.civic.exact.length + sections.civic.rest.length : scope ? inScope.length : 0;
  const ideaFirst = shouldShowIdeaFirst(Boolean(idea), exactCollections, idea?.foreign, idea, civicMatches);
  const matchedText = corrected ?? q;
  const regulationMatches = compound && <CompoundCard key={q} answer={compound} />;
  const language = LANGUAGES.find(([slug]) => slug === idea?.foreign)?.[1];
  // Regulations come first, except when the search names an agency, a law or a regulation.
  const named = exactCollections.some((collection) => NAMED_COLLECTIONS.has(collection));
  const absent = missing.filter((word) => !words.includes(word));
  const thing = thingIn(q);
  const noResults = !exact.length && !rest.length && !hasLive && !compound;
  const showTries = words.length > 0 || (asks(q) && !thing);
  const showStop = noResults && Boolean(list || !thing || words.length > 0 || only);
  return (
    <>
      <nav class="tags" aria-label="Search scope">
        <a class="tag" href={url.search(q)} aria-current={only ? undefined : 'true'}>All {manifest.lists.length} lists</a>
        <a class="tag" href={url.search(q, CIVIC_CORE)} aria-current={scope ? 'true' : undefined}>U.S. Civic Core</a>
        {sizes.filter(([n], i) => i < CHIPS || manifest.lists[n] === list).map(([n, size]) => (
          <a key={n} class="tag" href={url.search(q, manifest.lists[n].slug)} aria-current={manifest.lists[n] === list ? 'true' : undefined}>{manifest.lists[n].name} <span class="quiet">{count(size)}</span></a>
        ))}
      </nav>
      {inScope.length > 0 && corrected && <p class="note">Showing results for “{corrected}”.</p>}
      {inScope.length > 0 && partial && <p class="note">Some results match {found.soft ? 'only part of' : 'most of the words in'} “{matchedText}”.</p>}
      {inScope.length > 0 && words.length > 0 && <p class="note">Only names in other languages match “{matchedText}”. <Tries tries={words} /></p>}
      {from && <><h2>The regulation you came from</h2><Rows rows={[{ key: `cfr/${from.k}`, label: capital(from.n), code: from.c }]} resultKind="cfr" /></>}
      {asks(q) && !list && <FromHouse q={q} />}
      {rules && !named && rules.subjects.length > 0 && <><h2>Subjects with regulations</h2><Rows rows={subjectLines(rules.subjects, q)} start={4} resultKind="fr-topic" /></>}
      {rules && !named && !rules.subjects.length && rules.others.length > 0 && <><h2>Nearby subjects with regulations</h2><Rows rows={subjectLines(rules.others.map((topic) => ({ topic })), q)} start={4} resultKind="fr-topic" /></>}
      {rules && !named && <Titled q={q} {...rules} start={4} />}
      {idea && ideaFirst && (
        <>
          <p class="try"><a href="#records">Skip to {many(exact.length + rest.length, 'record')}</a></p>
          <IdeaView idea={idea} q={q} />
          <h2 id="records">Every record for “{matchedText}”</h2>
        </>
      )}
      {!exact.length && regulationMatches}
      {sections?.library.length
        ? <>
          {sections.civic.exact.length + sections.civic.rest.length > 0 && (
            <section>
              <h2>U.S. government &amp; civic records</h2>
              <RecordMatches key={q} q={matchedText} {...sections.civic} inside />
            </section>
          )}
          <section>
            <h2>Library &amp; subject vocabularies</h2>
            <GroupedMore key={q} numbers={sections.library} exact={exact} q={matchedText} />
          </section>
        </>
        : <RecordMatches key={JSON.stringify([q, only])} q={matchedText} exact={exact} rest={rest} />}
      {exact.length > 0 && regulationMatches}
      {code && <Fits key={code} value={code} />}
      <LiveMatches q={q} only={only} all={all} onState={onLive} />
      {idea && !ideaFirst && (
        <>
          <h2>{idea.foreign ? <span class="badge">{language ?? 'Other language'} match for “{q}”</span> : 'Also a subject in another list'}</h2>
          <IdeaView idea={idea} />
        </>
      )}
      {noResults && (
        <>
          {!asks(q) && !list && <FromHouse q={q} />}
          {showStop && (
            <div class="note stop">
              {list ? <p>Nothing in this list says “{q}”.</p> :
                !thing && <p>No {scope && 'U.S. Civic Core '}record has every word of “{q}”{absent.length > 0 && `. Nothing here says ${absent.map((w) => `“${w}”`).join(' or ')}`}.</p>}
              {showTries && <p>{words.length ? <Tries tries={words} /> : <OneThing />}</p>}
              {!showTries && !only && <p>Check the spelling or try another word. <OneThing /></p>}
              {only && <p><a href={url.search(q)}>Search every list</a></p>}
            </div>
          )}
        </>
      )}
    </>
  );
}

function SearchResults({ q, found }: { q: string; found: Found }) {
  const [hasLive, setHasLive] = useState(false);
  const compound = useLoad(() => found.checkCompound ? compoundSearch(q) : Promise.resolve(null), [q, found.checkCompound]);
  return <SearchContents q={q} found={found} compound={compound.state === 'ready' ? compound.value : null} hasLive={hasLive} onLive={setHasLive} />;
}

function SearchQuery({ q, only, rule }: { q: string; only: string; rule: string }) {
  const found = useLoad(async (isCurrent) => {
    drainColdShardBytes();
    const started = performance.now();
    const result = await find(q, only, rule);
    if (isCurrent()) {
      trackSearch({
        surface: 'search',
        route_template: '/search/',
        query_norm: q,
        engine_path: 'r2-shard',
        result_count: result.inScope.length,
        status: result.inScope.length === 0 ? 'zero' : 'ok',
        bytes: drainColdShardBytes(),
        latency_ms: Math.round(performance.now() - started),
        search_id: newSearchId(),
        filters: only ? `list=${only}` : '',
      });
    }
    return result;
  }, [q, only, rule]);
  return <Wait on={found}>{(result) => <SearchResults q={q} found={result} />}</Wait>;
}

export function Search({ q, only, rule = '' }: { q: string; only: string; rule?: string }) {
  useTitle(q ? `${q}: search` : 'Search');
  const scope = scopeFor(only);
  const list = manifest.lists[listNumber(only)];
  return (
    <>
      <h1>{list ? `Search ${list.name}` : 'Search'}</h1>
      <SearchBox value={q} label="Name, code or subject" list={scope} />
      {q && <SearchQuery key={JSON.stringify([q, scope, rule])} q={q} only={scope} rule={rule} />}
    </>
  );
}
