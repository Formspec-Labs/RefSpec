import { fits, listNumber, listsOfAll, manifest, nearest, record, search, titles, type Title } from './data.ts';
import { thingIn } from './house.tsx';
import { ideaOf, ideaSuggest, otherTopics, type Idea, type Topic } from './ideas.ts';
import { drainColdShardBytes, newSearchId, trackResultClick, trackSearch } from './telemetry.ts';
import { fold, titled, tokens } from './text.ts';
import { asks, meanings, titleRules, tries } from './tries.ts';
import { Kind, Rows, SearchBox, url, useLoad, useTitle, Wait, type Line } from './ui.tsx';
import { many, type Question } from './words.ts';

export const lineOf = (title: Title, kind = true): Line => {
  const list = manifest.lists[title.list];
  return {
    key: `${list.slug}/${title.local}`, label: title.label, code: title.code, part: title.part,
    note: kind ? <Kind list={list} more={title.status} /> : title.status && <small>{title.status}</small>,
  };
};

/** Why an exact match does not say what was searched for. A code or a citation has many spellings, so digits are left alone. */
export const calledLine = (title: Title, q: string): Line => {
  const line = lineOf(title);
  const same = [title.label, title.code].some((name) => name && fold(name) === fold(q));
  if (same || /\d/.test(q)) return line;
  // It can be another name, a wider thing or the whole that a part belongs to: "flu" leads to Infectious disease.
  return { ...line, note: <>{line.note}<small>“{q}” leads here</small></> };
};

const idKey = (local: string) => `id/${local}`;

/** Kinds of ID that a value could be. Listed examples are stronger than a matching format, so they come first. */
export function Fits({ value, none, resultKind }: { value: string; none?: string; resultKind?: string }) {
  const found = useLoad(() => fits(value), [value]);
  return (
    <Wait on={found}>
      {(all) => {
        const row = ({ definition: [local, label, , examples] }: (typeof all)[number]) => ({
          key: idKey(local), label, note: examples.length > 0 && <small>Such as {examples.slice(0, 2).join(' or ')}</small>,
        });
        // A format that accepts a plain sentence says nothing about a code.
        const listed = all.filter((f) => f.exact);
        const shaped = all.filter((f) => !f.exact && !f.loose);
        return (
          <>
            {none && !listed.length && !shaped.length && <p class="note stop">{none} <a href="/list/?id=id">See every kind of ID number</a>, or <a href={`/search/?q=${encodeURIComponent(value)}`}>search for “{value}”</a>.</p>}
            {listed.length > 0 && <><h2>{value} is a listed example of {many(listed.length, 'kind')} of ID</h2><Rows rows={listed.map(row)} resultKind={resultKind} /></>}
            {shaped.length > 0 && (
              <>
                <h2>It {listed.length ? 'also ' : ''}fits the format of {many(shaped.length, 'kind')} of ID</h2>
                <p class="quiet">Matching a format does not prove what it is.</p>
                <Rows rows={shaped.map(row)} start={5} resultKind={resultKind} />
              </>
            )}
          </>
        );
      }}
    </Wait>
  );
}

const MOST = 60;

async function answers(question: Question, text: string) {
  const { exact, all, missing } = await search(text);
  const wanted = new Set(question.lists.map(listNumber));
  if (!wanted.size) return { rows: await titles(exact.slice(0, 200)), tries: [] };
  const lists = await listsOfAll();
  const here = (found: number[]) => found.filter((n) => wanted.has(lists[n]));
  const rows = await titles(here(all).slice(0, MOST));
  // Offer another spelling only when this page can answer it.
  const words = missing.length ? await Promise.all(tokens(text).map((word) => (missing.includes(word) ? nearest(word) : word))) : [];
  const other = words.join(' ');
  return { rows, tries: words.length && words.every(Boolean) && here((await search(other)).all).length ? [other] : [] };
}

/** Other words to search for, when these find nothing. */
export const Tries = ({ tries, path = '/search/' }: { tries: string[]; path?: string }) => tries.length > 0 && (
  <>Try {tries.map((word, i) => <>{i > 0 && ' or '}<a href={`${path}?q=${encodeURIComponent(word)}`}>{word}</a></>)}.</>
);

/** What the house says of a thing that a question names. */
export function FromHouse({ q }: { q: string }) {
  const thing = thingIn(q);
  if (!thing) return null;
  const { name, topic, lead, says, rule } = thing;
  const word = name === 'Christmas tree' ? name : name.toLowerCase();
  return <p class="note">One regulation on “{word}”: {says} See <a href={url.record(`cfr/${lead}`)}>{rule}</a>, or <a href={url.record(`fr-topic/${topic}`)}>every regulation under that subject</a>.</p>;
}

/** For a question that finds nothing. Both examples find regulations. */
export const OneThing = ({ path = '/search/' }: { path?: string }) => (
  <>Search for one thing at a time, such as {['popcorn', 'toys'].map((word, i) => <>{i > 0 && ' or '}<a href={`${path}?q=${word}`}>{word}</a></>)}.</>
);

/** The regulations whose title has the words, then those whose title has a related name. A second meaning can be a wider thing, as
 * Aircraft is for drones, so it counts only when the first has none. */
export async function titledRules(text: string, all: number[], lists: Uint8Array, idea: Idea | null, second: Idea | null) {
  const said = await titleRules(text, all, lists);
  const known = new Set(said.map(({ local }) => local));
  return { said, renamed: (idea?.p ?? second?.p ?? []).filter(([part]) => !known.has(part) && known.add(part)) };
}

export const Titled = ({ q, said, renamed, start = 12 }: Awaited<ReturnType<typeof titledRules>> & { q: string; start?: number }) => (
  <>
    {said.length > 0 && <><h2>Regulations with “{q}” in the title</h2><Rows rows={said.map((t) => lineOf(t, false))} start={start} resultKind="cfr" /></>}
    {renamed.length > 0 && (
      <>
        <h2>Regulations with a related name</h2>
        <Rows rows={renamed.map(([part, label, code, name]) => ({ key: `cfr/${part}`, label, code, note: <small>Matches “{name}”</small> }))} start={start} resultKind="cfr" />
      </>
    )}
  </>
);

/** Whether another name of a heading starts with the words, as "Daycare centers" does for "Day care centers". */
async function alsoCalled(text: string, key: string) {
  const start = `${fold(text)} `;
  return ((await record(key))?.a ?? []).some(([name]) => `${fold(name)} `.startsWith(start));
}

/** `by` is the thing whose name led here, and `also` marks a second meaning of the words. */
export interface Subject { topic: Topic; by?: string; also?: boolean }

/** A subject can have no regulations, and a regulation can name a thing that its subjects do not. So this answers with
 * the subjects, the regulations that name it in their titles, and, when no subject has any, the subjects one step away
 * that do and others to try. */
async function covering(text: string) {
  const [{ all }, lists, { idea, second }] = await Promise.all([search(text), listsOfAll(), meanings(text)]);
  const topic = listNumber('fr-topic');
  const [found, rules] = await Promise.all([titles(all.filter((n) => lists[n] === topic).slice(0, MOST)), titledRules(text, all, lists, idea, second)]);
  const subjects = new Map<string, Topic>();
  await Promise.all(found.map(async ({ local, label }) => {
    const item = await record(`fr-topic/${local}`);
    const sum = (item?.e ?? []).filter(([group]) => group === 'regulations').reduce((total, [, , rows]) => total + rows.length, 0);
    subjects.set(local, [local, label, sum]);
  }));
  const filed = found.filter(({ label }) => titled(text, label)).map(({ local }): Subject => ({ topic: subjects.get(local)! })).filter(({ topic: [, , sum] }) => sum);
  for (const subject of subjectsOf(idea, second)) if (!filed.some((f) => f.topic[0] === subject.topic[0])) filed.push(subject);
  let others = idea ? otherTopics(idea) : [];
  if (!idea && !filed.length) {
    // An everyday word can be part of a longer name, as "phones" is of "Cell phones".
    const near = await Promise.all((await ideaSuggest(text)).map(async ([key, name]) => (titled(text, name) || await alsoCalled(text, key) ? ideaOf(key) : null)));
    const every = near.flatMap((other) => [...(other?.t ?? []), ...(other?.o ?? [])]);
    others = [...new Map(every.map((t) => [t[0], t])).values()].slice(0, 5);
  }
  // Income has no regulations of its own, but Wages and Pensions, one step below it, do. A subject that only shares
  // a word with it, such as Income taxes, does not answer for it.
  const shown = new Set(filed.map(({ topic: [, name] }) => name.toLowerCase()));
  const narrower = idea && !idea.r ? (idea.nr ?? []).filter(([, name]) => !shown.has(name.toLowerCase())) : [];
  const none = !filed.length && !narrower.length && !rules.said.length && !rules.renamed.length;
  return { subjects: filed, narrower, named: idea?.n ?? text, ...rules, others: filed.length ? [] : others, none, words: none ? await tries(text, true) : [] };
}

export const subjectLines = (subjects: Subject[], q: string) => subjects.map(({ topic: [key, label, rules, see], by, also }): Line => ({
  key: `fr-topic/${key}`, label, note: <small>{many(rules, 'regulation')}{also && `. One list puts “${q}” under ${by}`}{see && by && `. The Federal Register puts “${by}” under this subject`}</small>,
}));

/** The subjects with regulations that the words lead to. */
export function subjectsOf(idea: Idea | null, second: Idea | null): Subject[] {
  const found = new Map<string, Subject>();
  for (const [by, also] of [[idea, false], [second, true]] as const) {
    for (const topic of by?.t ?? []) if (!found.has(topic[0])) found.set(topic[0], { topic, by: by!.n, also });
  }
  return [...found.values()];
}

function Covering({ question, q }: { question: Question; q: string }) {
  const found = useLoad(async (isCurrent) => {
    drainColdShardBytes();
    const started = performance.now();
    const result = await covering(q);
    if (isCurrent()) {
      const result_count = result.subjects.length + result.narrower.length + result.said.length + result.renamed.length;
      trackSearch({
        surface: 'question',
        route_template: question.path,
        query_norm: q,
        engine_path: 'r2-shard',
        result_count,
        status: result_count === 0 ? 'zero' : 'ok',
        bytes: drainColdShardBytes(),
        latency_ms: Math.round(performance.now() - started),
        search_id: newSearchId(),
      });
    }
    return result;
  }, [q]);
  return (
    <Wait on={found}>
      {({ subjects, narrower, named, said, renamed, others, words, none }) => (
        <>
          {(asks(q) || none) && <FromHouse q={q} />}
          {subjects.length > 0 && <><h2>Subjects that match “{q}”</h2><Rows rows={subjectLines(subjects, q)} resultKind="fr-topic" /></>}
          {narrower.length > 0 && (
            <>
              <p class="note">No regulation is filed under “{named}” itself.</p>
              <h2>More specific subjects with federal regulations</h2>
              <ul class="rows">{narrower.map(([key, name, rules], i) => <li key={key}><a class="row" href={url.idea(key)} onClick={() => trackResultClick({ item_id: key, result_kind: 'idea', rank: i + 1 })}><b>{name}</b><small>{many(rules, 'regulation')}</small></a></li>)}</ul>
            </>
          )}
          {none && thingIn(q) && words.length > 0 && <p class="note"><Tries tries={words} path={question.path} /></p>}
          {none && !thingIn(q) && (
            <p class="note stop">No regulation title or subject here has “{q}”. {words.length ? <Tries tries={words} path={question.path} /> : asks(q) ? <OneThing path={question.path} /> : !others.length && 'Try another word.'} {!others.length && <a href="/list/?id=fr-topic">Browse every subject</a>}</p>
          )}
          <Titled q={q} said={said} renamed={renamed} />
          {others.length > 0 && <><h2>Other subjects to try</h2><Rows rows={subjectLines(others.map((topic) => ({ topic })), q)} resultKind="fr-topic" /></>}
        </>
      )}
    </Wait>
  );
}

const Examples = ({ question }: { question: Question }) => <><h2>Try one of these</h2><Rows rows={question.try.map(([key, label]) => ({ key, label }))} /></>;

export function Ask({ question, q }: { question: Question; q: string }) {
  useTitle(q ? `${q}: ${question.ask}` : question.ask);
  const covers = question.path === '/rules/';
  const found = useLoad(async (isCurrent) => {
    if (!q || covers) return null;
    drainColdShardBytes();
    const started = performance.now();
    const result = await answers(question, q);
    if (isCurrent()) {
      trackSearch({
        surface: 'question',
        route_template: question.path,
        query_norm: q,
        engine_path: 'r2-shard',
        result_count: result.rows.length,
        status: result.rows.length === 0 ? 'zero' : 'ok',
        bytes: drainColdShardBytes(),
        latency_ms: Math.round(performance.now() - started),
        search_id: newSearchId(),
      });
    }
    return result;
  }, [question, q]);
  const guess = question.path === '/code/';
  return (
    <>
      <h1>{question.ask}</h1>
      <SearchBox value={q} label={question.box} action={question.path} go={question.go} />
      {covers && q ? <Covering question={question} q={q} /> : <Wait on={found}>
        {(result) =>
          result ? (
            <>
              {result.rows.length > 0 && <><h2>{guess ? 'Records with exactly this name or code' : `Matches for “${q}”`}</h2><Rows rows={result.rows.map((t) => lineOf(t, question.lists.length !== 1))} start={guess ? 8 : 12} resultKind="record" /></>}
              {!result.rows.length && !guess && <>
                <p class="note stop">{question.none} <Tries tries={result.tries} path={question.path} /> <a href={url.search(q)}>Search everything for “{q}”</a>, or <a href={url.list(question.lists[0])}>browse the list</a>.</p>
                <Examples question={question} />
              </>}
              {guess && <Fits value={q} none={result.rows.length ? undefined : question.none} resultKind="id" />}
            </>
          ) : guess ? (
            <>
              <p class="try">Try {['01001', 'P000197', '0970-AD30', 'BOEM'].map((c) => <a href={`/code/?q=${c}`}><code>{c}</code></a>)}</p>
              <p class="below"><a href="/list/?id=id">See every kind of ID number</a></p>
            </>
          ) : (
            <Examples question={question} />
          )
        }
      </Wait>}
    </>
  );
}
