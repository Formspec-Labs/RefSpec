import { fits, listNumber, listsOfAll, manifest, search, titles, type Title } from './data.ts';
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
  const { exact, all, suggestion } = await search(text);
  const wanted = new Set(question.lists.map(listNumber));
  if (!wanted.size) return { rows: await titles(exact.slice(0, 200)), suggestion: null };
  const lists = await listsOfAll();
  const rows = await titles(all.filter((n) => wanted.has(lists[n])).slice(0, MOST));
  return { rows, suggestion };
}

export function Ask({ question, q }: { question: Question; q: string }) {
  useTitle(q ? `${q}: ${question.ask}` : question.ask);
  const found = useLoad(async () => (q ? answers(question, q) : null), [question, q]);
  const guess = question.path === '/code/';
  return (
    <>
      <h1>{question.ask}</h1>
      <SearchBox value={q} label={question.box} action={question.path} go={question.go} />
      <Wait on={found}>
        {(result) =>
          result ? (
            <>
              {result.rows.length > 0 && <><h2>{guess ? 'Records with exactly this name or code' : `Matches for “${q}”`}</h2><Rows rows={result.rows.map((t) => lineOf(t, question.lists.length !== 1))} start={guess ? 8 : 12} /></>}
              {!result.rows.length && !guess && <p class="note stop">{question.none} {result.suggestion && <a href={`${question.path}?q=${encodeURIComponent(result.suggestion)}`}>Search for {result.suggestion}</a>}</p>}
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
      </Wait>
    </>
  );
}
