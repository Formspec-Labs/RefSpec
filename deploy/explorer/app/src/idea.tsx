import { manifest, record } from './data.ts';
import { ideaOf, inList, listOfMember, memberKey, shares, topicMembers, type Idea, type Member, type Near } from './ideas.ts';
import { lined, Preview, Rows, Section, url, useLoad, useTitle, Wait } from './ui.tsx';
import { fold } from './text.ts';
import { capital, many } from './words.ts';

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

const HOW: Record<Member[3], string> = {
  '': 'The record this idea starts from',
  same: 'Published as the same thing',
  close: 'Published as nearly the same thing',
  derived_2hop: 'Matched through two published links that each say the terms mean the same thing',
  words: 'Matched by RefSpec, because it uses the same words',
};

/** The same word can name another thing, so this stands beside each such record. */
const ONLY_WORDS = 'Same word, perhaps another meaning';

/** Topics are the one list that AI reviewers matched. */
const how = (member: Member) =>
  listOfMember(member).slug === 'fr-topic' && ['same', 'close'].includes(member[3]) ? `Matched by RefSpec AI reviewers as ${member[3] === 'same' ? '' : 'nearly '}the same thing` : HOW[member[3]];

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

function Rules({ idea }: { idea: Idea }) {
  const rules = useLoad(() => rulesOn(idea), [idea]);
  return (
    <Wait on={rules}>
      {(rows) => rows.length > 0 && <Section title={`${many(rows.length, 'federal regulation')} filed under it`}><Rows rows={rows} start={4} /></Section>}
    </Wait>
  );
}

/** One idea in every list and language that has it. */
export function IdeaView({ idea, title: Title = 'h2', q = '' }: { idea: Idea; title?: 'h1' | 'h2'; q?: string }) {
  const abroad = LANGUAGES.map(([slug, name, code]) => ({ name, code, words: inList(idea, slug) })).filter((l) => l.words.length);
  const asks = ASK.flatMap(([slug, what, link]) => inList(idea, slug).slice(0, 1).map((m) => ({ what, word: m[2].replaceAll('--', ' '), link, code: codeOf(slug), how: m[3] })));
  const near: [string, Near[] | undefined][] = [['Wider', idea.w], ['Narrower', idea.v], ['Related', idea.s]];
  return (
    <>
      <div class="field">
        <Title class="name">{idea.n}</Title>
        {q && fold(q) !== fold(idea.n) && <p class="quiet">Another name for “{q}”</p>}
        {Title === 'h1' && manifest.ideas.graph && <p class="crumb"><a href={url.path(idea.k)}>Play a path from here</a></p>}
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
      {idea.r && <Rules idea={idea} />}
      {idea.t?.filter(([, , , see]) => see).map(([key, name, rules]) => (
        <p>The Federal Register puts “{idea.n}” under <a href={url.record(`fr-topic/${key}`)}>{name}</a>, with {many(rules, 'regulation')}.</p>
      ))}
      <div class="two">
        {idea.f && (
          <Section title="How each one sees it" side="The shelf each list puts it on">
            <ul class="rows">
              {idea.f.map(([list, terms, how]) => <li class="shelf"><span>{WHO[manifest.lists[list].slug] ?? manifest.lists[list].name}{how === 'words' && <small> {ONLY_WORDS}</small>}</span><b class="serif">{capital(terms.map(calm).join(', '))}</b></li>)}
            </ul>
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
      <details class="below">
        <summary>The {many(idea.m.length, 'record')} behind this, and how each was matched</summary>
        <Rows rows={idea.m.map((m) => ({ key: memberKey(m), label: m[2], note: <small>{listOfMember(m).name}. {how(m)}</small> }))} start={30} />
      </details>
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
