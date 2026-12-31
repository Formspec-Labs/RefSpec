import { useState } from 'preact/hooks';
import { listOf, manifest, record, type List, type Source } from './data.ts';
import { connectStart, ideaOf, inList, listOfMember, memberKey, otherTopics, REVIEWED_LISTS, shares, tierOf, topicMembers, type Idea, type Member, type Near } from './ideas.ts';
import { lined, Preview, Rows, Section, url, useLoad, useTitle, Wait, wideHeading, type Line, type Loaded } from './ui.tsx';
import { fold } from './text.ts';
import { attested, capital, GRADE, many, NEAR, WORDS_ONLY } from './words.ts';

/** The lists that name an idea in another language. */
export const LANGUAGES: [slug: string, name: string, code: string][] = [
  ['ndl', 'Japanese', 'ja'], ['gnd', 'German', 'de'], ['rameau', 'French', 'fr'], ['bne', 'Spanish', 'es'], ['bncf', 'Italian', 'it'], ['yso', 'Finnish', 'fi'],
];
export const codeOf = (slug: string) => LANGUAGES.find(([s]) => s === slug)?.[2];

/** Whose view of the world each list holds. */
const WHO: Record<string, string> = {
  lcsh: 'Library of Congress', mesh: 'Medical research', eurovoc: 'European Union law', gemet: 'European Environment Agency', nasa: 'NASA',
  'eurovoc-group': 'European Union law', osti: 'Energy Department', icpsr: 'Social science data archive', elsst: 'European social science archives',
};

const query = (text: string) => encodeURIComponent(text);
const exact = (text: string) => query(`"${text}"`);
/** Collections that can be searched with the word their own list uses. */
const ASK: [slug: string, what: string, link: (word: string) => string][] = [
  ['mesh', 'Medical papers on PubMed', (w) => `https://pubmed.ncbi.nlm.nih.gov/?term=${query(`"${w}"[MeSH Terms]`)}`],
  ['fr-topic', 'Federal Register rules and notices', (w) => `https://www.federalregister.gov/documents/search?conditions%5Bterm%5D=${exact(w)}`],
  ['nasa', 'NASA technical reports', (w) => `https://ntrs.nasa.gov/search?q=${exact(w)}`],
  ['osti', 'Energy Department research', (w) => `https://www.osti.gov/search/semantic:${query(w)}`],
  ['ndl', 'Books in Japan', (w) => `https://ndlsearch.ndl.go.jp/en/search?cs=bib&keyword=${query(w)}`],
  ['gnd', 'Books in Germany', (w) => `https://portal.dnb.de/opac.htm?method=simpleSearch&query=${query(w)}`],
  ['rameau', 'Books in France', (w) => `https://catalogue.bnf.fr/rechercher.do?motRecherche=${query(w)}&critereRecherche=0&depart=0&facetteModifiee=ok`],
  ['bne', 'Books in Spain', (w) => `https://datos.bne.es/find?s=${query(w)}`],
];

/** The same word can name another thing, so this stands beside each such record. */
const ONLY_WORDS = WORDS_ONLY.split(' — ')[0];

/** What a row says before the heading's own record has loaded, or when it holds no source for the match. */
const HOW: Record<Member[3], string> = {
  '': 'The record this idea starts from',
  same: 'Stated by a publisher',
  close: 'Stated by a publisher',
  derived_2hop: 'Through two published matches that each say the terms mean the same thing',
  words: '',
};
const REVIEWED = 'Matched by RefSpec AI reviewers';
const GRADES: Record<Member[3], string> = { '': '', same: GRADE.same, close: GRADE.close, derived_2hop: GRADE.same, words: ONLY_WORDS };

/** ELSST shouts, and MeSH numbers its shelves. */
const calm = (term: string) => (term === term.toUpperCase() && term.length > 5 ? term.toLowerCase() : term);

export function Definition({ idea }: { idea: Idea }) {
  if (!idea.d) return null;
  const [text, list, label] = idea.d;
  const source = manifest.lists[list];
  return <p><small>{source.slug === 'mesh' ? 'MeSH' : source.publisher}{label && ` (${label})`}: </small>{capital(text)}</p>;
}

export const StepName = ({ to: [, name, via] }: { to: Near }) => <>{name}{via && <small> via {via}</small>}</>;

export function Tags({ to, label, go }: { to: Near[]; label: string; go?: (to: Near) => void }) {
  return (
    <p class="tags">
      <Preview items={to} label={label.toLowerCase()}>{(step) => go
        ? <button type="button" class="tag" onClick={() => go(step)}><StepName to={step} /></button>
        : <a class="tag" href={url.idea(step[0])}><StepName to={step} /></a>}
      </Preview>
    </p>
  );
}

async function rulesOn(idea: Idea) {
  const topics = await Promise.all(topicMembers(idea).map((m) => record(memberKey(m))));
  const all = topics.flatMap((t) => t?.e ?? []).filter(([group]) => group === 'regulations').flatMap(([, , found]) => found);
  const rows = new Map(all.map(([list, local, label, code]) => [local, { key: `${manifest.lists[list].slug}/${local}`, label: capital(label), code }]));
  return [...rows.values()].sort((a, b) => Number(shares(idea.n, b.label)) - Number(shares(idea.n, a.label)));
}

function Rules({ rules }: { rules: Loaded<Line[]> }) {
  return (
    <Wait on={rules}>
      {(rows) => rows.length > 0 && <Section title={`${many(rows.length, 'federal regulation')} filed under it`}><Rows rows={rows} start={4} /></Section>}
    </Wait>
  );
}

/** A subject with its own count of regulations. The count belongs to that subject, never to the one on this page. */
const Counted = ({ to }: { to: [href: string, name: string, count: number][] }) => (
  <p class="tags">{to.map(([href, name, count]) => <a class="tag" href={href}>{name} <span class="badge">{many(count, 'rule')}</span></a>)}</p>
);

/** Where the regulations near an idea are: under the topic that the Federal Register sends its name to, under a
 * narrower subject, or in a title that names it.
 * `filed` holds the ones that are, once they have loaded, so that a title that names the idea is not listed twice. */
function Leads({ idea, mentions, filed }: { idea: Idea; mentions: boolean; filed: Line[] | null }) {
  const sent = (idea.t ?? []).filter(([, , , see]) => see).map(([key, name, rules]) => (
    <p>The Federal Register puts “{idea.n}” under <a href={url.record(`fr-topic/${key}`)}>{name}</a>, with {many(rules, 'regulation')}.</p>
  ));
  const narrower = (idea.nr ?? []).map(([key, name, count]): [string, string, number] => [url.idea(key), name, count]);
  const others = otherTopics(idea).map(([key, name, count]): [string, string, number] => [url.record(`fr-topic/${key}`), name, count]);
  const own = new Set(filed?.map((rule) => rule.key));
  const parts = mentions && filed ? (idea.p ?? []).filter(([part]) => !own.has(`cfr/${part}`)) : [];
  const subjects = narrower.length + others.length > 0;
  if (!sent.length && !subjects && !parts.length) return null;
  const found = (
    <>
      {narrower.length > 0 && <><h3 class="sub">More specific subjects with federal regulations</h3><Counted to={narrower} /></>}
      {others.length > 0 && <><h3 class="sub">Other subjects with regulations</h3><Counted to={others} /></>}
      {parts.length > 0 && (
        <>
          <h3 class="sub">{idea.r ? 'Other regulations' : 'Regulations'} mentioning this in their titles</h3>
          <Rows rows={parts.map(([part, label, code, name]) => ({ key: `cfr/${part}`, label, code, note: name.toLowerCase() !== idea.n.toLowerCase() && <small>Its title says “{name}”</small> }))} start={4} />
        </>
      )}
    </>
  );
  if (!idea.r) return <Section title="No federal regulation is filed under it">{sent}{found}</Section>;
  const what = [subjects && 'Nearby subjects with federal regulations', parts.length > 0 && 'other regulations mentioning this'].filter(Boolean).join(', and ');
  return <>{sent}{what && <details class="below"><summary>{capital(what)}</summary>{found}</details>}</>;
}

/** Who states each match of the heading that an idea starts from, by how it matched and the record's address. */
async function statedBy(idea: Idea): Promise<Map<string, Source[]>> {
  const found = new Map<string, Source[]>();
  for (const [group, sources, rows] of (await record(idea.k))?.e ?? []) {
    if (group !== 'same' && group !== 'close') continue;
    for (const [list, local] of rows) found.set(`${group} ${manifest.lists[list].slug}/${local}`, sources.map((s) => manifest.sources[s]));
  }
  return found;
}

export function memberAttribution(member: Member, heading: List, stated: Loaded<Map<string, Source[]> | null>): string {
  const list = listOfMember(member);
  const how = member[3];
  const who = stated.state === 'ready' ? stated.value : null;
  const sources = who?.get(`${how} ${memberKey(member)}`) ?? [];
  if (sources.length) {
    return sources.map((source) => attested(source, [[heading.publisher, 'the heading'], [list.publisher, 'this record']])).join('. ');
  }
  return REVIEWED_LISTS.has(list.slug) && (how === 'same' || how === 'close') ? REVIEWED : HOW[how];
}

/** The starting record and its matches by type. Sources load when the reader opens the list. */
function Behind({ idea }: { idea: Idea }) {
  const [open, setOpen] = useState(false);
  const stated = useLoad(async () => (open ? statedBy(idea) : null), [open, idea.k]);
  if (!idea.m.length) return null;
  const heading = listOf(idea.k);
  const row = (member: Member): Line => {
    const list = listOfMember(member);
    const says = memberAttribution(member, heading, stated);
    return { key: memberKey(member), label: member[2], note: <small>{[list.name, GRADES[member[3]], says].filter(Boolean).join('. ')}</small> };
  };
  const [root, ...matches] = idea.m;
  const [stand, weighed, worded] = ([1, 2, 3] as const).map((tier) => matches.filter((m) => tierOf(m[3], listOfMember(m).slug) === tier));
  const near = weighed.filter((m) => m[3] === 'close');
  return (
    <Section title="Records behind this subject">
      <details onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>Show {many(idea.m.length, 'source record')}</summary>
        <div class="tier">
          {matches.length > 0 && <h3 class="sub">Starting record</h3>}
          <Rows rows={[row(root)]} />
        </div>
        {stand.length > 0 && (
          <div class="tier">
            <h3 class="sub">Stated by a publisher as the same</h3>
            <Rows rows={stand.map(row)} start={30} />
          </div>
        )}
        {weighed.length > 0 && (
          <div class="tier weighed">
            <h3 class="sub">Reviewed, chained or nearly the same</h3>
            <Rows rows={weighed.map(row)} start={30} />
            {near.length > 0 && (
              <details>
                <summary>How near matches affect connections</summary>
                <p>{NEAR}</p>
                {near.some((m) => listOfMember(m).slug === 'fr-topic') && <p>When a Federal Register topic is a near match, regulations filed under that topic also count on this page.</p>}
              </details>
            )}
          </div>
        )}
        {worded.length > 0 && (
          <details class="tier words">
            <summary>{WORDS_ONLY} <span class="quiet">({many(worded.length, 'record')})</span></summary>
            <Rows rows={worded.map(row)} start={30} />
          </details>
        )}
      </details>
    </Section>
  );
}

/** One idea in every list and language that has it. */
export function IdeaView({ idea, title: Title = 'h2', q = '' }: { idea: Idea; title?: 'h1' | 'h2'; q?: string }) {
  const abroad = LANGUAGES.map(([slug, name, code]) => ({ name, code, words: inList(idea, slug) })).filter((l) => l.words.length);
  const asks = ASK.flatMap(([slug, what, link]) => inList(idea, slug).slice(0, 1).map((m) => ({ what, word: m[2].replaceAll('--', ' '), link, code: codeOf(slug), how: m[3] })));
  const near: [string, Near[] | undefined][] = [['Wider', idea.w], ['Narrower', idea.v], ['Related', idea.s]];
  const shelf = ([list, terms]: NonNullable<Idea['f']>[number]) => <li class="shelf"><span>{WHO[manifest.lists[list].slug] ?? manifest.lists[list].name}</span><b class="serif">{capital(terms.map(calm).join(', '))}</b></li>;
  const shelves = (idea.f ?? []).filter(([, , how]) => how !== 'words');
  const worded = (idea.f ?? []).filter(([, , how]) => how === 'words');
  // On its own page. A search already lists the regulations whose titles use one of its names.
  const page = Title === 'h1';
  const start = connectStart(idea);
  const rules = useLoad(async () => (idea.r ? rulesOn(idea) : []), [idea]);
  return (
    <>
      <div class="field">
        <Title class={wideHeading(idea.n) ? 'name wide' : 'name'}>{idea.n}</Title>
        {q && fold(q) !== fold(idea.n) && <p class="quiet">“{q}” leads here</p>}
        {page && manifest.ideas.graph && <p class="crumb"><a href={url.path(idea.k)}>Play a path from here</a></p>}
        {idea.st && <p class="badge">{idea.st}</p>}
        {idea.also?.length ? (
          <div class="also">
            <span>Also under this name</span>
            <ul>
              {idea.also.map(([key, name, rules = 0, status]) => (
                <li key={key}>
                  <a href={url.idea(key)}>{name}</a>
                  {rules > 0 && ` (${many(rules, 'federal regulation')})`}
                  {status && ` — ${status}`}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <Definition idea={idea} />
        {abroad.length > 0 && (
          <ul class="abroad">
            {abroad.map(({ name, code, words: [first, ...rest] }) => (
              <li><b lang={code}>{lined(first[2])}</b><small>{name}{rest.length > 0 && <>, also <span lang={code}>{rest.map((m) => lined(m[2])).join(', ')}</span></>}</small></li>
            ))}
          </ul>
        )}
      </div>
      {idea.r && <Rules rules={rules} />}
      <Leads idea={idea} mentions={page} filed={idea.r ? (rules.state === 'ready' ? rules.value : null) : []} />
      {start && <p class="below"><a href={url.connect(start[0])}>Connect to an agency or law</a>{start[1] !== idea.n && <small> through the Federal Register topic “{start[1]}”</small>}</p>}
      <div class="two">
        {idea.f && (
          <Section title="How each one sees it" side="The shelf each list puts it on">
            {shelves.length > 0 && <ul class="rows">{shelves.map(shelf)}</ul>}
            {worded.length > 0 && (
              <details class="tier words">
                <summary>{WORDS_ONLY} <span class="quiet">({many(worded.length, 'shelf', 'shelves')})</span></summary>
                <ul class="rows">{worded.map(shelf)}</ul>
              </details>
            )}
          </Section>
        )}
        {asks.length > 0 && (
          <Section title="Ask in their words" side="Each link searches with the word that place uses">
            <ul class="rows">
              {asks.map(({ what, word, link, code, how }) => <li><a class="row" href={link(word)} target="_blank" rel="noopener"><b>{what}</b><small>“<span lang={code}>{word}</span>”{how === 'words' && `. ${ONLY_WORDS}`}</small></a></li>)}
            </ul>
          </Section>
        )}
      </div>
      {near.some(([, to]) => to) && (
        <Section title="Keep going">{near.map(([name, to]) => to && <><h3 class="sub">{name}</h3><Tags key={idea.k + name} to={to} label={name} /></>)}</Section>
      )}
      <Behind idea={idea} />
    </>
  );
}

export function IdeaPage({ id }: { id: string }) {
  const found = useLoad(() => ideaOf(id), [id]);
  const idea = found.state === 'ready' ? found.value : null;
  useTitle(idea?.n ?? 'Idea');
  return (
    <Wait on={found}>
      {() => (idea ? (
        <>
          <IdeaView idea={idea} title="h1" />
          <p class="below"><a href={url.search(idea.n)}>Search every record for {idea.n}</a></p>
        </>
      ) : (
        <><h1>That idea is not here</h1><p>Look it up by name on the <a href="/search/">search page</a>.</p></>
      ))}
    </Wait>
  );
}
