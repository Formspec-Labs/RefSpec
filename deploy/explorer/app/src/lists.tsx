import { browse, listNumber, manifest, roots, type List } from './data.ts';
import { Collections, Icon, Preview, Rows, SearchBox, Section, url, useLoad, useTitle, Wait } from './ui.tsx';
import { COLLECTIONS, count, day, many, QUESTIONS, RIGHTS } from './words.ts';

const ListRow = ({ list }: { list: List }) => (
  <li><a class="row" href={url.list(list.slug)}><b>{list.name}</b><small>{many(list.count, 'record')}. {list.about}</small></a></li>
);

export function Lists({ only }: { only: string }) {
  const group = COLLECTIONS.find(([id]) => id === only);
  useTitle(group ? group[1] : 'Browse all');
  if (!group) return <><h1>Browse all</h1><Collections /></>;
  const lists = manifest.lists.filter((l) => l.collection === only).sort((a, b) => b.count - a.count);
  return (
    <>
      <p class="crumb"><a href="/lists/">Browse all</a></p>
      <h1>{group[1]}</h1>
      <p class="try">{QUESTIONS.filter((q) => q.icon === only).map((q) => <a href={q.path}>{q.ask}</a>)}</p>
      <ul class="rows">{lists.map((list) => <ListRow list={list} />)}</ul>
    </>
  );
}

function Linked({ list }: { list: List }) {
  const at = listNumber(list.slug);
  const pairs = manifest.between.filter(([a, b]) => a === at || b === at);
  if (!pairs.length) return null;
  return (
    <Section title="Lists it links to">
      <div class="rows">
        <Preview key={list.slug} items={pairs} label="lists">{([a, b, n]) => {
          const other = manifest.lists[a === at ? b : a];
          return <a class="row" href={url.list(other.slug)}><b>{other.name}</b><small>{many(n, 'link')}</small></a>;
        }}</Preview>
      </div>
    </Section>
  );
}

const PER_ROOTS = 24;

export function ListPage({ slug, page }: { slug: string; page: number }) {
  const list = manifest.lists[listNumber(slug)];
  useTitle(list?.name ?? 'List not found');
  const rows = useLoad(async () => (list ? browse(slug, page) : []), [slug, page]);
  const tops = useLoad(async () => (list?.roots ? roots(slug) : []), [slug]);
  if (!list) return <><h1>There is no list with that name</h1><p><a href="/lists/">Browse all</a></p></>;
  const group = COLLECTIONS.find(([id]) => id === list.collection)!;
  const last = list.pages.length - 1;
  return (
    <>
      <div class="rec">
        <p class="kind"><Icon name={list.collection} /><a href={`/lists/?in=${group[0]}`}>{group[1]}</a></p>
        <h1>{list.name}</h1>
        <p class="state">{list.about}</p>
        <p class="quiet">{[many(list.count, 'record'), list.defined > 0 && `${count(list.defined)} with descriptions`, list.parts > 0 && many(list.parts, 'group')].filter(Boolean).join(' · ')}</p>
      </div>
      <Section title={`Find one of ${many(list.count, 'record')}`}><SearchBox label={`Search ${list.name}`} list={slug} /></Section>
      {page === 0 && list.best.length > 0 && <details class="below" open>
        <summary>Examples from this list</summary>
        <Rows rows={list.best.map(([local, label, code]) => ({ key: `${slug}/${local}`, label, code }))} />
      </details>}
      {page === 0 && (
        <Wait on={tops}>
          {(found) => found.length > 0 && (
            <Section title="Broadest terms" side={list.roots > found.length ? `The ${found.length} largest of ${count(list.roots)}` : undefined}>
              <Rows rows={found.map(([local, label, code, n]) => ({ key: `${slug}/${local}`, label, code, note: <small>{many(n, 'narrower term')}</small> }))} start={PER_ROOTS / 2} />
            </Section>
          )}
        </Wait>
      )}
      <Section title={list.parts > 0 ? 'The whole list, by group' : 'The whole list'} side={last > 0 ? `Page ${count(page + 1)} of ${count(last + 1)}` : undefined}>
        <Wait on={rows}>
          {(found) => <Rows key={`${slug}/${page}`} rows={found.map(([local, label, code, part]) => ({ key: `${slug}/${local}`, label, code, part }))} start={50} />}
        </Wait>
        {last > 0 && (
          <div class="pages">
            {page > 0 && <a href={url.list(slug, page - 1)}>Previous page</a>}
            {page < last && <a href={url.list(slug, page + 1)}>Next page</a>}
            <form class="jump" action="/list/">
              <input type="hidden" name="id" value={slug} />
              <label>Start at <select name="page" key={page} onChange={(e) => e.currentTarget.form!.requestSubmit()}>
                {list.pages.map((first, i) => <option value={i + 1} selected={i === page}>{first}</option>)}
              </select></label>
            </form>
          </div>
        )}
      </Section>
      <Linked list={list} />
      <Section title="Where this list comes from"><ListFacts list={list} /></Section>
    </>
  );
}

export function ListFacts({ list, uri }: { list: List; uri?: string }) {
  const [license, terms] = RIGHTS[list.rights];
  return (
    <dl class="facts">
      <dt>List</dt><dd><a href={url.list(list.slug)}>{list.name}</a></dd>
      <dt>Publisher</dt><dd>{list.publisher}</dd>
      {uri && <><dt>This record</dt><dd><a href={uri}>See it at the source</a></dd></>}
      {list.source && <><dt>The whole list</dt><dd><a href={list.source}>See it at the source</a></dd></>}
      {list.date && <><dt>Dated</dt><dd>{day(list.date)}</dd></>}
      <dt>License</dt><dd>{license}. {terms}</dd>
    </dl>
  );
}
