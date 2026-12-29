import { fits, listNumber, listsOfAll, manifest, record, search, titles, type Title } from './data.ts';
import { ideaNamed, ideaOf, ideaSuggest, type Idea, type Topic } from './ideas.ts';
import { titled } from './text.ts';
import { Kind, Rows, SearchBox, useLoad, useTitle, Wait, type Line } from './ui.tsx';
import { many, type Question } from './words.ts';

export const lineOf = (title: Title, kind = true): Line => {
  const list = manifest.lists[title.list];
  return {
    key: `${list.slug}/${title.local}`, label: title.label, code: title.code, part: title.part,
    note: kind ? <Kind list={list} more={title.status} /> : title.status && <small>{title.status}</small>,
  };
};

const idKey = (local: string) => `id/${local}`;

/** Kinds of ID that a value could be. Listed examples are stronger than a matching format, so they come first. */
export function Fits({ value }: { value: string }) {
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
            {listed.length > 0 && <><h2>{value} is a listed example of {many(listed.length, 'kind')} of ID</h2><Rows rows={listed.map(row)} /></>}
            {shaped.length > 0 && (
              <>
                <h2>It {listed.length ? 'also ' : ''}fits the format of {many(shaped.length, 'kind')} of ID</h2>
                <p class="quiet">Matching a format does not prove what it is.</p>
                <Rows rows={shaped.map(row)} start={5} />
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
  const { exact, all, tries } = await search(text);
  const wanted = new Set(question.lists.map(listNumber));
  if (!wanted.size) return { rows: await titles(exact.slice(0, 200)), tries: [] };
  const lists = await listsOfAll();
  const rows = await titles(all.filter((n) => wanted.has(lists[n])).slice(0, MOST));
  return { rows, tries };
}

/** Other words to search for, when these find nothing. */
export const Tries = ({ tries, path = '/search/' }: { tries: string[]; path?: string }) => tries.length > 0 && (
  <>Try {tries.map((word, i) => <>{i > 0 && ' or '}<a href={`${path}?q=${encodeURIComponent(word)}`}>{word}</a></>)}.</>
);

/** The regulations whose title has the words, then those whose title has another name for the same thing. */
export async function titledRules(text: string, all: number[], lists: Uint8Array, idea?: Idea | null) {
  const cfr = listNumber('cfr');
  const found = await titles(all.filter((n) => lists[n] === cfr).slice(0, MOST));
  const said = found.filter((part) => !part.status && titled(text, part.label));
  const known = new Set(said.map(({ local }) => local));
  return { said, renamed: (idea?.p ?? []).filter(([part]) => !known.has(part)) };
}

export const Titled = ({ q, said, renamed, start = 12 }: Awaited<ReturnType<typeof titledRules>> & { q: string; start?: number }) => (
  <>
    {said.length > 0 && <><h2>Regulations with “{q}” in the title</h2><Rows rows={said.map((t) => lineOf(t, false))} start={start} /></>}
    {renamed.length > 0 && (
      <>
        <h2>Regulations that use another name for it</h2>
        <Rows rows={renamed.map(([part, label, code, name]) => ({ key: `cfr/${part}`, label, code, note: <small>Matches “{name}”</small> }))} start={start} />
      </>
    )}
  </>
);

/** A subject can have no regulations, and a regulation can name a thing that its subjects do not. So this answers with
 * the subjects, the regulations that name it in their titles, and, when no subject has any, others to try. */
async function covering(text: string) {
  const [{ all, tries }, lists, idea] = await Promise.all([search(text), listsOfAll(), ideaNamed(text)]);
  const topic = listNumber('fr-topic');
  const [found, rules] = await Promise.all([titles(all.filter((n) => lists[n] === topic).slice(0, MOST)), titledRules(text, all, lists, idea)]);
  const subjects = new Map<string, Topic>();
  await Promise.all(found.map(async ({ local, label }) => {
    const item = await record(`fr-topic/${local}`);
    const sum = (item?.e ?? []).filter(([group]) => group === 'regulations').reduce((total, [, , rows]) => total + rows.length, 0);
    subjects.set(local, [local, label, sum]);
  }));
  const filed = found.map(({ local }) => subjects.get(local)!).filter(([, , sum]) => sum);
  for (const own of idea?.t ?? []) if (!subjects.get(own[0])?.[2]) filed.push(own);
  let others = idea?.o ?? [];
  if (!idea && !filed.length && text.trim().length > 3) {
    // An everyday word can be part of a longer name, as "phones" is of "Cell phones".
    const near = await Promise.all((await ideaSuggest(text)).map(([key]) => ideaOf(key)));
    const every = near.flatMap((other) => [...(other?.t ?? []), ...(other?.o ?? [])]);
    others = [...new Map(every.map((t) => [t[0], t])).values()].slice(0, 5);
  }
  return { subjects: filed, ...rules, others: filed.length ? [] : others, name: idea?.n, tries };
}

function Covering({ question, q }: { question: Question; q: string }) {
  const found = useLoad(() => covering(q), [q]);
  const lines = (topics: Topic[], name?: string) => topics.map(([key, label, rules, see]): Line => ({
    key: `fr-topic/${key}`, label, note: <small>{many(rules, 'regulation')}{name && see && `. The Federal Register puts “${name}” under this subject`}</small>,
  }));
  return (
    <Wait on={found}>
      {({ subjects, said, renamed, others, name, tries }) => (
        <>
          {subjects.length > 0 && <><h2>Subjects that match “{q}”</h2><Rows rows={lines(subjects, name)} /></>}
          {!subjects.length && !said.length && !renamed.length && (
            <p class="note stop">No regulation here matches “{q}”. The rules may use another word. <Tries tries={tries} path={question.path} /> {!others.length && <a href="/list/?id=fr-topic">Browse every subject</a>}</p>
          )}
          <Titled q={q} said={said} renamed={renamed} />
          {others.length > 0 && <><h2>Other subjects to try</h2><Rows rows={lines(others)} /></>}
        </>
      )}
    </Wait>
  );
}

export function Ask({ question, q }: { question: Question; q: string }) {
  useTitle(q ? `${q}: ${question.ask}` : question.ask);
  const covers = question.path === '/rules/';
  const found = useLoad(async () => (q && !covers ? answers(question, q) : null), [question, q]);
  const guess = question.path === '/code/';
  return (
    <>
      <h1>{question.ask}</h1>
      <SearchBox value={q} label={question.box} action={question.path} go={question.go} />
      {covers && q ? <Covering question={question} q={q} /> : <Wait on={found}>
        {(result) =>
          result ? (
            <>
              {result.rows.length > 0 && <><h2>{guess ? 'Records with exactly this name or code' : `Matches for “${q}”`}</h2><Rows rows={result.rows.map((t) => lineOf(t, question.lists.length !== 1))} start={guess ? 8 : 12} /></>}
              {!result.rows.length && !guess && <p class="note stop">{question.none} <Tries tries={result.tries} path={question.path} /></p>}
              {guess && <Fits value={q} />}
            </>
          ) : guess ? (
            <>
              <p class="try">Try {['01001', 'P000197', '0970-AD30', 'BOEM'].map((c) => <a href={`/code/?q=${c}`}><code>{c}</code></a>)}</p>
              <p class="below"><a href="/list/?id=id">See every kind of ID number</a></p>
            </>
          ) : (
            <><h2>Try one of these</h2><Rows rows={question.try.map(([key, label]) => ({ key, label }))} /></>
          )
        }
      </Wait>}
    </>
  );
}
