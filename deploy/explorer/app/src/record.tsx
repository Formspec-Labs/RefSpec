import type { ComponentChildren } from 'preact';
import { useState } from 'preact/hooks';
import { hasEnded, history, manifest, namesFor, results, record, samBridge, type AgencyEvent, type Extra, type Group, type Item, type List, type Move, type Neighbor, type Ref, type Source } from './data.ts';
import { ideasFor } from './ideas.ts';
import { ListFacts } from './lists.tsx';
import { lineOn } from './house.tsx';
import { LinkMap } from './map.tsx';
import { Fits } from './question.tsx';
import { Act, actArticle, Icon, lined, Preview, Rows, Says, SearchBox, Section, url, useLoad, useTitle, Wait, wideHeading } from './ui.tsx';
import { cites, citesName, isAct, nearOf } from './connect.ts';
import { purpose } from './text.ts';
import { attested, CITING, count, CROSS, day, GRADE, GROUPS, language, LIMIT, many, matchDirection, namedLawLinks, nth, placeState, said, sectionsOf, uscStateText, WORDS_ONLY, WROTE } from './words.ts';

const keyOf = ([list, local]: Neighbor) => `${manifest.lists[list].slug}/${local}`;
const Links = ({ refs }: { refs: Ref[] }) => (
  <>{refs.map(([key, name], i) => <>{i > 0 && (i === refs.length - 1 ? ' and ' : ', ')}<a href={url.record(key)}>{name}</a></>)}</>
);

/** Agency names take "the" in a sentence, as the Customs Service does and U.S. Customs and Border Protection does not. */
const Named = ({ refs, state = '' }: { refs: Ref[]; state?: string }) => (
  <>{refs.map(([key, name], i) => <>{i > 0 && (i === refs.length - 1 ? ' and ' : ', ')}{key.startsWith('agency/') && !/^(The |U\.S\. |ACTION$)/i.test(name) && 'the '}<a href={url.record(key)}>{state && name.endsWith(state) ? name.slice(0, -state.length) : name}</a></>)}</>
);
/** The state in a county's name, which a sentence on that county need not repeat. */
const stateOf = (name: string) => name.slice(name.lastIndexOf(','));

/** Everyone in the list of sources states each of these links. */
type Edge = [Group, Source[], Neighbor[]];
const edgesOf = (item: Item): Edge[] => (item.e ?? []).map(([group, sources, found]) => [group, sources.map((s) => manifest.sources[s]), found]);
const inGroup = (edges: Edge[], ...groups: Group[]) => edges.filter(([group]) => groups.includes(group));
const total = (edges: Edge[]) => new Set(edges.flatMap(([, , all]) => all.map((n) => keyOf(n)))).size;

const codeCite = (local: string) => local.replace('-', ' U.S.C. § ').replaceAll('_', ' ');
/** Whether a note cites a section "et seq.", so that the rule rests on more than that section. */
const onward = (note = '', local: string) => note.replaceAll(/(?<=U\.S\.C\.)(?=\d)/g, ' ').replaceAll(/(?<=[\w)])\(\w{1,4}\)/g, '').replaceAll(/[()]/g, ' ').split(/\bet\.? seq/i).slice(0, -1).some((before) => before.trimEnd().replace(/,$/, '').endsWith(` ${local.split('-').slice(1).join('-')}`));
export const sameLawNote = (all: NonNullable<Extra['acts']>, key: string, index: number) => {
  const within = all[index][4];
  if (within) return `. It is part of ${actArticle(within)}${within}`;
  const first = all.findIndex(([other]) => other === key);
  if (first >= index) return '';
  const verb = all[first][4] === all[index][1] ? 'It includes' : 'It is part of the same law as';
  return `. ${verb} ${actArticle(all[first][1])}${all[first][1]}`;
};

/** A law without a name of its own goes by its number, not by the long title after it. */
const lawNamed = (local: string, name: string) => <Act act={[`law/${local}`, name.replace(/^(Public Law [\d-]+): .*/, '$1'), '']} />;

/** The tax code is the one title that people know by its name. */
const CodeTitleName = ({ title }: { title: string }) => <>{title === '26' && 'the '}<a href={url.record(`usc-title/${title}`)}>{title === '26' ? 'Internal Revenue Code' : `Title ${title} of the U.S. Code`}</a></>;

/** How much of a note is about these sections. One cited "et seq." stands for the rest of its act, so it counts as ten more. What a note adds for single sections of the rule does not. */
const weight = (sections: string[], note = '') => sections.length + (sections.some((one) => onward(note.split(/\bSections? [^;]*?also issued/)[0], one)) ? 10 : 0);
const inOrder = (acts: NonNullable<Extra['acts']>, note = '') => [...acts].sort((one, other) => weight(other[3], note) - weight(one[3], note));

/** Three things or more, or things with commas of their own, need semicolons between them. */
const listed = (all: ComponentChildren[], long = all.length > 2) => all.map((one, i) => <>{i > 0 && (i === all.length - 1 ? (long ? '; and ' : ' and ') : (long ? '; ' : ', '))}{one}</>);

/** Sections as a note prints them, so that a range is not two sections. */
const pieces = (sections: string[], ranges: NonNullable<Extra['ranges']>) => {
  const run = new Map(ranges.map(([first, last]) => [first, last]));
  const ends = new Set(sections.filter((one) => sections.includes(run.get(one) ?? '')).map((one) => run.get(one)!));
  return sections.filter((one) => !ends.has(one) || ends.has(run.get(one) ?? '')).map((one): [string, string?] => (ends.has(run.get(one) ?? '') ? [one, run.get(one)] : [one]));
};
const piece = ([first, last]: [string, string?]) => (last ? `${codeCite(first).replace('§', '§§')} to ${last.slice(last.indexOf('-') + 1).replaceAll('_', ' ')}` : codeCite(first));
const Cited = ({ sections, ranges, note }: { sections: string[]; ranges: NonNullable<Extra['ranges']>; note?: string }) => {
  const all = pieces(sections, ranges);
  return <>{all.map(([first, last], i) => <>{i > 0 && (i === all.length - 1 ? ' and ' : ', ')}<a href={url.record(`usc/${first}`)}>{codeCite(first).replace('§', last ? '§§' : '§')}</a>{last && <> to <a href={url.record(`usc/${last}`)}>{last.slice(last.indexOf('-') + 1).replaceAll('_', ' ')}</a></>}{onward(note, last ?? first) && ' onward'}</>)}</>;
};

const places = (sections: NonNullable<Extra['sections']>) => new Set(sections.map(([, title, section]) => `${title} ${section}`)).size;

/** Whether a record page's top answer sentence already displayed `item.d`. */
export const answerFor = ({ item, list, edges, past, ended }: { item: Item; list: List; edges: Edge[]; past: Awaited<ReturnType<typeof history>> | null; ended?: boolean }): { content: ComponentChildren; usesDescription: boolean } => {
  const plain = (content: ComponentChildren) => ({ content, usesDescription: false });
  const x = item.x ?? {};
  const key = `${list.slug}/${item.k}`;
  const written = inGroup(edges, 'writes').flatMap(([, , all]) => all);
  const writes = written.length > 0 && <>It {ended ? 'wrote' : 'writes'} {many(written.length, 'part')} of the Code of Federal Regulations, in {many(new Set(written.map(([, local]) => local.split('-')[0])).size, 'title')}.</>;
  const next = past?.events.filter((e) => e.from.some(([k]) => k === key)).at(-1);
  if (next && past) {
    const to = results(next);
    if (next.open) return plain(<>Its work began to move to <Named refs={to} /> on {day(next.date)}, but it is still in place. {writes}</>);
    const latest = past.latest.filter(([k]) => k !== key && !to.some(([t]) => t === k));
    const said = list.slug === 'county' ? <>Census data has used <Named refs={to} state={stateOf(item.n)} /> in its place since {day(next.date)}.</> : next.became ? <>It became <Named refs={to} /> on {day(next.date)}.</> : next.closed ? <>It closed on {day(next.date)}. Its work had gone to <Named refs={to} />.</> : <>Its work went to {next.renamedSince && 'what is now '}<Named refs={to} /> on {day(next.date)}.</>;
    return plain(<>{said}{latest.length > 0 && latest.length < 4 && <> That line now leads to <Named refs={latest} />.</>}</>);
  }
  if (x.closed) return plain(<>It ended on {day(x.closed[0])}.</>);
  if (x.ended) return plain(<>It has ended. The {list.publisher} says: “{/^\p{Ll}/u.test(x.ended) && '… '}{x.ended.endsWith('.') ? x.ended : `${x.ended} …`}”</>);
  if (past?.events.length) return plain(<>It is still in place after the changes below. {writes}</>);
  if (writes) return plain(writes);
  const use = inGroup(edges, 'use');
  if (use.length) return plain(<>Its publisher says to use <Links refs={use.flatMap(([, , all]) => all).map((n) => [keyOf(n), lined(n[2], keyOf(n))])} /> instead.</>);
  if (list.slug === 'law' && x.sections) {
    // Rows with no title are places outside the Code, such as the Revised Statutes of 1874.
    const coded = x.sections.filter(([, title]) => title);
    const titles = new Set(coded.map(([, title]) => title));
    const congress = Number(key.match(/^law\/(\d+)-\d+$/)?.[1]);
    const [made, page] = x.act ?? [];
    // A later act can rename a law: the Food Stamp Act of 1964 is the Food and Nutrition Act of 2008. Many a yearly act is named for the next year.
    const renamed = made && Number(item.n.match(/^(?!Public Law ).*\bAct of (\d{4})$/)?.[1]) > Number(made.slice(0, 4)) + 1;
    const when = made ? ` It became law on ${day(made)}${page ? ` (${page})` : ''}${renamed ? ', before it had this name' : ''}.` : page ? ` It is printed at ${page}.` : '';
    const from = congress ? <>An act of Congress, passed by the {nth(congress)} Congress ({1787 + 2 * congress} to {1789 + 2 * congress}).{when} </> : /^law\/\d{4}-ch/.test(key) ? 'An act of Congress. ' : '';
    if (!from) {
      const linked = namedLawLinks(namesFor(list.slug, x.names).laws);
      if (linked.length) return plain(<>The House lists this name for <Links refs={linked} /> and does not say which act of Congress made it.</>);
      return plain(<>The House lists this name for part of the U.S. Code and does not say which act of Congress made it.</>);
    }
    if (coded.length) return plain(<>{from}Its text went to {many(places(coded), 'place')} in {many(titles.size, 'title')} of the U.S. Code.</>);
    if (x.sections.length) return plain(<>{from}The House’s table does not place its text in the U.S. Code of today.</>);
    return plain(<>{from}The House’s table does not list it, so none of its text is known to be in the U.S. Code.</>);
  }
  if (list.slug === 'usc') {
    const last = x.years?.at(-1)?.[1];
    // A number in use today can have held other text, and a note once printed here is not the section.
    const went = x.state === 'current' ? [] : (x.to ?? []).filter(([, , , , here]) => !here).map((ref) => usc(ref));
    return plain(<>{uscStateText(x.state, went.length > 0)}{went.length > 0 && <>{went.length > 3 ? `${went.length} places, listed below` : listed(went)}.</>}{x.state === 'gone' && last && <> It last appeared in {last}.</>}{x.of && <> It is {x.of[3] ? `section ${x.of[3]}` : 'part'} of <Act act={x.of} />.</>}</>);
  }
  if (list.slug === 'cfr') {
    if (x.gone) return plain(<>It is not in the Code of Federal Regulations now. {x.indexed ? <>Only the Office of the Federal Register's index of {day(x.gone)} names it.</> : <>RefSpec last has it from {day(x.gone)}.</>}</>);
    const laws = inGroup(edges, 'authority').flatMap(([, , all]) => all);
    const agencies = inGroup(edges, 'writtenby').flatMap(([, , all]) => all);
    // An office that the Federal Register does not list comes with the agency it belongs to, which is the better known.
    const known = agencies.filter(([n]) => manifest.lists[n].slug === 'agency');
    // The Treasury's rules name both the bureau and the Fiscal Service it is part of, which sounds like one agency twice.
    const bureau = known.some(([, local]) => local === 'bureau-of-the-fiscal-service');
    const who = known.length ? known.filter(([, local]) => !bureau || local !== 'fiscal-service') : agencies;
    const plural = who.length > 1 || who[0]?.[1] === 'monetary-offices';
    const writer = who.length > 0 && <>{/^(U\.S\. Customs|Federal Prison Industries)/.test(who[0][2]) ? '' : 'The '}<Links refs={who.map((n) => [keyOf(n), n[2]])} /> {ended ? 'wrote' : plural ? 'write' : 'writes'} it. </>;
    const acts = x.acts ?? [];
    const ranges = x.ranges ?? [];
    const note = x.authority?.[0];
    const inCode = laws.filter(([n]) => manifest.lists[n].slug === 'usc').map(([, local]) => local);
    const whole = ranges.every(([, , one]) => one) && (x.ranges || !inGroup(edges, 'spans').length);
    // Other acts can lie between two sections of one act. The page still names the act and the range as the note prints them.
    const plainRanges = whole || (x.ranges && ranges.every(([first, last]) => acts.some(([, , , sections]) => sections.includes(first) && sections.includes(last))));
    const titled = inGroup(edges, 'cites').flatMap(([, , all]) => all).filter(([n]) => manifest.lists[n].slug === 'usc-title').map(([, title]) => title);
    // A note can cite whole chapters, as in "47 U.S.C. chs. 1, 2". The other titles here are cited for their appendix.
    const chapters = titled.filter((title) => new RegExp(`\\b${title} U\\.? ?S\\.? ?C\\.?,? (Subtitle [IVX]+ and )?(chapters?\\b|chap\\b\\.?|chs?\\.)`, 'i').test(note ?? '')).map((title) => <>parts of <CodeTitleName title={title} /></>);
    // Each section comes with its act. What is left is a law cited by its number, an order, or a title that is itself a law.
    const loose = inCode.filter((one) => !acts.some(([, , , sections]) => sections.includes(one)));
    const rest = laws.filter(([n, local]) => manifest.lists[n].slug !== 'usc' && !acts.some(([act]) => act === `${manifest.lists[n].slug}/${local}`));
    // Pages name the title of a cited chapter only when the note cites few laws.
    const among = (x.linked === 'some' || (x.linked === 'chapters' && laws.length > 3)) && ', among others';
    if (laws.length && laws.length < 4 && plainRanges) {
      const refs = [
        ...chapters,
        ...inOrder(acts, note).map((act) => {
          const only = act[3].length === 1 && onward(note, act[3][0]);
          return <><Act act={act} />, {only ? 'starting at' : 'at'} <Cited sections={act[3]} ranges={ranges} note={only ? '' : note} /></>;
        }),
        ...(loose.length === 1 && !onward(note, loose[0]) ? laws.filter(([n, local]) => manifest.lists[n].slug === 'usc' && local === loose[0]).map((n) => <Links refs={[[keyOf(n), n[2]]]} />) : loose.length ? [<Cited sections={loose} ranges={ranges} note={note} />] : []),
        ...rest.map(([n, local, name]) => (manifest.lists[n].slug === 'eo' ? <><a href={url.record(`eo/${local}`)}>Executive Order {local}</a>{!/^Executive Order/.test(name) && <>, “{name}”</>}</> : lawNamed(local, name))),
      ];
      // Only a note with nothing left unlinked, for the whole rule, can say what the rule rests on.
      // One with a scope of its own, or with a law that a single section is "also issued under", can't.
      return plain(<>{writer}{x.linked === 'all' && whole && !x.authority?.[1] && !/\bissued under\b/i.test(note ?? '') ? 'It rests on ' : 'It cites '}{listed(refs, true)}{among}.</>);
    }
    if (laws.length && note) {
      const cited = rest.filter(([n]) => manifest.lists[n].slug === 'law');
      // A title that Congress enacted whole is itself the law, so its sections go by the title.
      const named = [
        ...inOrder(acts, note).map((act) => ({ size: weight(act[3], note), comma: Boolean(act[2]) || act[1].includes(','), node: <Act act={act} /> })),
        ...byTitle(loose, (one) => one.split('-')[0]).map(([title, all]) => ({ size: weight(all, note), comma: false, node: <CodeTitleName title={title} /> })),
        ...cited.map(([, local, name]) => ({ size: 1, comma: name.includes(','), node: lawNamed(local, name) })),
      ].sort((one, other) => other.size - one.size);
      const long = named.length > 2 || named.some(({ comma }) => comma);
      const nodes = named.slice(0, 3).map(({ node }) => node);
      if (whole && !rest.length && named.length < 4 && !among) return plain(<>{writer}It cites sections of {listed(nodes, long)}.</>);
      const others = among || !whole || cited.length < rest.length || named.length > 3;
      return plain(<>{writer}It cites {nodes.length ? listed(nodes, long) : 'executive orders'}{others && nodes.length > 0 && ', among others'}{!nodes.length && among && ' and other authorities'}.</>);
    }
    if (x.authority && titled.length && titled.length < 4) return plain(<>{writer}It cites {listed(titled.map((title) => <CodeTitleName title={title} />))}{among}.</>);
    if (x.authority) return plain(<>{writer}Its authority note is below.</>);
    if (writer) return plain(writer);
  }
  if (list.slug === 'omb-form') {
    const now = x.requests?.[0];
    const agency = inGroup(edges, 'runby').flatMap(([, , all]) => all).map((n): Ref => [keyOf(n), n[2]]);
    const whose = x.office ? <>{x.office}{agency.length > 0 && <>, part of <Links refs={agency} /></>}</> : agency.length > 0 && <Links refs={agency} />;
    const { over } = formStatus(x, list.date);
    return plain(now ? <>{whose && (now[1] ? <>Agency: {whose}. </> : <>Its number starts with the code of {agency.length > 0 && !x.office && 'the '}{whose}. </>)}{now[1] ? (now[3] ? <>{over ? 'Its approval ran' : 'Approved'} through {day(now[3])}.</> : <>The latest request is listed as {now[1].toLowerCase()}.</>) : <>RefSpec holds only other agencies’ requests to use it{now[3] ? <>, the latest approved through {day(now[3])}</> : ''}.</>}</> : <>It appears only in the government’s 2001 inventory, with no title.{whose && <> Its number starts with the code of {agency.length > 0 && !x.office && 'the '}{whose}.</>}</>);
  }
  if (list.slug === 'eo') {
    const [ended, back] = (['endedby', 'restoredby'] as const).map((group) => inGroup(edges, group).flatMap(([, , all]) => all));
    return plain(<>{x.signed ? <>President {x.president} signed it on {day(x.signed)}.</> : x.president ? <>President {x.president} signed it. The National Archives’ table gives no day for its signing.</> : <>The National Archives’ tables of titles start in 1937, so RefSpec has only its number.{inGroup(edges, 'endedby', 'changedby').length > 0 && ' Later orders on this page may say more.'}</>}{ended.length > 0 && <> <Links refs={[...ended].sort((a, b) => parseInt(a[1]) - parseInt(b[1])).map((n) => [keyOf(n), n[3] || n[2]])} /> later revoked or replaced it{ended.length > 1 && ', or parts of it'}.</>}{back.length > 0 && <> <Links refs={back.map((n) => [keyOf(n), n[3] || n[2]])} /> put it back in force.</>}</>);
  }
  const rules = total(inGroup(edges, 'regulations'));
  if (rules) return plain(<>{many(rules, 'part')} of the Code of Federal Regulations {rules === 1 ? 'is' : 'are'} filed under this subject.</>);
  const about = item.d ?? x.basis ?? x.unmatched;
  return { content: about ? <>{about}</> : null, usesDescription: Boolean(item.d) };
};

/** What a dated change did, between the old names and the new ones. */
const change = (e: AgencyEvent, county: boolean) => (county ? 'gave way in Census data to' : e.open ? 'began to hand over to' : e.closed ? 'closed. Its work had gone to' : e.became ? 'became' : e.renamedSince ? 'handed over to what is now' : 'handed over to');

function Timeline({ events, county }: { events: AgencyEvent[]; county: boolean }) {
  return (
    <ul class="tl">
      {events.map((e) => (
        <li>
          <b>{day(e.date)}</b>
          <Links refs={e.from} /> {change(e, county)} <Named refs={results(e)} state={county ? stateOf(e.from[0][1]) : ''} />.
          {e.basis && <small>{e.basis}</small>}
          {e.records.length > 0 && <small>Source: {e.records.map(([cite, href], i) => <>{i > 0 && ', '}<a href={href}>{cite}</a></>)}</small>}
          {(e.why.length > 0 || e.to.some(([, , took]) => took)) && (
            <details>
              <summary>{e.to.some(([, , took]) => took) ? 'What each took' : 'More about this change'}</summary>
              {e.to.filter(([, , took]) => took).map(([, name, took]) => <p><b>{name}:</b> {took}</p>)}
              {e.why.map((note) => <p>{note}</p>)}
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}

/** GovInfo ends some titles from 1957 to 1974 near the 255th character, often inside a word. Its scans hold no sign of which. */
export const mayBeCut = ({ k, d = '' }: Item) => /^(8[5-9]|9[0-3])-/.test(k) && d.length >= 245 && d.length <= 262 && !/other purposes\W*$/.test(d);

const LONG = 900;

/** Most notes are a line. The tax rules' runs to fifty screens. */
function Quote({ text }: { text: string }) {
  const [all, setAll] = useState(text.length <= LONG);
  return (
    <blockquote class="quote">
      {all ? text : `${text.slice(0, text.lastIndexOf(' ', LONG))}…`}
      {!all && <button type="button" class="more" onClick={() => setAll(true)}>Show the whole note</button>}
    </blockquote>
  );
}

const byTitle = <T,>(all: T[], title: (one: T) => string) => {
  const groups = new Map<string, T[]>();
  for (const one of all) {
    const key = title(one);
    const group = groups.get(key);
    if (group) group.push(one);
    else groups.set(key, [one]);
  }
  return [...groups].sort((a, b) => b[1].length - a[1].length);
};

/** Tens of titles, each with its parts. The largest come first. */
/** Whether some text of a law was repealed, or moved in more or fewer steps than its page can follow. */
function gone({ sections, moved = [] }: Extra) {
  const followed = new Set(moved.filter(([, , , parts]) => parts === 1).map(([, , old]) => old));
  return sections!.some(([, title, section, state]) => state && !(/^Rev\. T/.test(state) && section?.split(', ').every((one: string) => followed.has(`${title} U.S.C. § ${one.toLowerCase()}`))));
}

/** A law that the House lists only by name. Most regulations cite it by its place in the Code. */
function OnlyNamed({ item }: { item: Item }) {
  const linked = namedLawLinks(namesFor('law', item.x!.names).laws);
  const found = useLoad(() => citesName(item), [item]);
  return <Wait on={found}>{([n, more]) => <p>{n > 0 && `${many(n, 'regulation')} ${n === 1 ? 'cites' : 'cite'} this law by name. `}{more > 0 && <>{many(more, 'regulation')} {more === 1 ? 'cites' : 'cite'} {linked.length > 3 ? 'the U.S. Code sections it names' : <Links refs={linked} />}.</>}{!n && !more && `No regulation here cites this law by name. ${LIMIT}`}</p>}</Wait>;
}

/** Whether any regulation leads back to a law. A law with none says what that does and does not mean. */
function Rests({ item }: { item: Item }) {
  // A name that the House lists for part of the Code, with no act behind it, has nothing that it wrote.
  if (!isAct(`law/${item.k}`)) return <OnlyNamed item={item} />;
  const found = useLoad(() => cites(item), [item]);
  return <Wait on={found}>{([n, all]) => <p>{n ? `${many(n, 'regulation')} ${n === 1 ? 'cites' : 'cite'}` : 'No regulation here cites'} this law or a U.S. Code section that it wrote or changed.{all > n && ` ${n ? count(all - n) + ' more' : many(all, 'regulation')} may do so, through a range of sections or a section that was split up or partly repealed when its title was rewritten.`}{!all && ` ${LIMIT}`}{gone(item.x!) && ' This leaves out text since repealed, or moved to where RefSpec cannot follow it.'}</p>}</Wait>;
}

function Parts({ edges }: { edges: Edge[] }) {
  const [all, setAll] = useState(false);
  const groups = byTitle(edges.flatMap(([, , n]) => n), ([, local]) => local.split('-')[0]);
  return (
    <>
      {groups.slice(0, all ? groups.length : 5).map(([title, parts]) => (
        <><h3 class="sub">{title} CFR <span class="quiet">{many(parts.length, 'part')}</span></h3><Rows rows={parts.map((n) => ({ key: keyOf(n), label: n[2], code: n[3] }))} start={4} /></>
      ))}
      {groups.length > 5 && !all && <button type="button" class="more" onClick={() => setAll(true)}>Show {many(groups.length - 5, 'more title')}</button>}
    </>
  );
}

/** Several rows can point to one place. Rank bars by distinct places, then by title number. */
export const lawBars = (sections: NonNullable<Extra['sections']>) => byTitle(sections, ([, title]) => String(title))
  .map(([title, moves]) => ({ title, moves, size: places(moves) }))
  .sort((a, b) => b.size - a.size || a.title.localeCompare(b.title, 'en', { numeric: true }));

function LawPlaces({ sections, moved = [], unheld = [] }: { sections: NonNullable<Extra['sections']>; moved?: Extra['moved']; unheld?: string[] }) {
  const now = new Map(byTitle(moved, ([, , old]) => old));
  const none = new Set(unheld);
  /** Where text is now that the House's table puts at these old sections. */
  const today = (title: string, places: string) => [...new Set(places.split(', ').flatMap((one) => now.get(`${title} U.S.C. § ${one.toLowerCase()}`) ?? []).map(([local]) => local))];
  const groups = lawBars(sections);
  const most = groups[0].size;
  return (
    <ul class="bars">
      {groups.map(({ title, moves, size }) => (
        <li class="bar">
          <b>{title === 'null' ? 'Outside the Code' : /^\d+$/.test(title) ? <a href={url.record(`usc-title/${title}`)}>Title {title}</a> : `Title ${title.replace(/ App\.$/, ', appendix')}`}</b><span>{count(size)}</span>
          <i style={{ width: `${(size / most) * 100}%` }} />
          <details>
            <summary>See each part of the law</summary>
            <ul class="places">
              {moves.map(([act, , section, state]) => (
                <li>{act ? sectionsOf(act) : 'The law'} went to {section ? section.split(', ').map((one: string, n: number) => <>{n > 0 && ', '}{/^(Rev\. T|I\.R\.C)/.test(state ?? '') ? `§ ${one.replace(/ nts?$/, '')}` : <Placed title={title} place={one.replace(/ nts?$/, '')} none={none} />}{/ nts?$/.test(one) && ' as a note'}</>) : title === 'null' ? 'no title of the Code' : 'this title, with no section named'}{state && <small> {placeState(state)}</small>}{today(title, section ?? '').length > 0 && <>. It is now {today(title, section).map((local, n) => <>{n > 0 && ', '}<a href={url.record(`usc/${local}`)}>{local.replace('-', ' U.S.C. § ')}</a></>)}</>}</li>
              ))}
              {/* The table names no section of the old appendix, but the Code's own notes do. */}
              {title === '5 App.' && moved.filter(([, , old]) => old.endsWith('(5 U.S.C. App.)')).map(([local, act, old]) => <li>{act ? sectionsOf(act) : 'The law'} wrote or changed {old}. It is now <a href={url.record(`usc/${local}`)}>{local.replace('-', ' U.S.C. § ')}</a></li>)}
            </ul>
          </details>
        </li>
      ))}
    </ul>
  );
}

/** One place in the House's table. A range, or the table of sections ahead of a chapter, is no one section to link to. */
function Placed({ title, place, none }: { title: string; place: string; none: Set<string> }) {
  if (place.includes('prec')) return <>{/\bnts?\b/.test(place) ? 'a note' : 'the table'} ahead of {place.replace(/\s*(\bnts?\b\.?|prec\.?)\s*/g, '').replace(/^(ch\. )?/, (chapter) => (chapter ? 'chapter ' : '§ '))}</>;
  const key = `${title}-${place.toLowerCase()}`;
  return title === 'null' || none.has(key) ? <>§ {place}</> : <a href={url.record(`usc/${key}`)}>§ {place}</a>;
}

const usc = ([title, section, local, note]: Move) => {
  const name = `${title} U.S.C. § ${section}`;
  return <>{note && 'a note under '}{local ? <a href={url.record(`usc/${local}`)}>{name}</a> : name}</>;
};

/** Laws in the order that Congress passed them. A law of one Congress goes by its number, and an older act by its year and chapter. */
const age = (key: string) => {
  const [, first, chapter, number] = key.match(/^law\/(\d+)-(ch)?(\d+)/) ?? [];
  return first ? (chapter ? Number(first) : 1787 + 2 * Number(first)) + Number(number) / 1e4 : Infinity;
};

/** Each law once, by what it did to the text itself. The law that the section is part of comes first, and notes and dropped text last. Between them, the oldest comes first. */
const lawsOf = ({ laws, of }: Extra) => {
  const still = ([, , , , note, state]: NonNullable<Extra['laws']>[number]) => Number(!note && !state);
  const once = new Map([...laws!].sort((a, b) => still(a) - still(b)).map((law) => [law[0], law]));
  return [...once.values()].sort((a, b) => Number(b[0] === of?.[0]) - Number(a[0] === of?.[0]) || still(b) - still(a) || age(a[0]) - age(b[0]));
};

function CodeSection({ x, title }: { x: Extra; title: string }) {
  return (
    <>
      {Boolean(x.subs?.length) && <details class="below">
        <summary>{many(x.subs!.length, 'subsection')}</summary>
        <ul class="wrapped">{x.subs!.map((sub) => <li>({sub})</li>)}</ul>
      </details>}
      {x.laws!.length > 0 && (
        <Section title="Laws that wrote or changed it">
          <Rows rows={lawsOf(x).map(([key, label, code, act, note, state]) => ({ key, label, code, note: <small>{[act && `${sectionsOf(act)} of the law`, note && 'printed as a note', state && placeState(state)].filter(Boolean).join(', ')}</small> }))} />
        </Section>
      )}
      {x.before && (
        <Section title="Laws behind its text, before it moved here">
          <Rows rows={x.before.map(([key, label, code, act, old, parts]) => ({ key, label, code, note: <small>{[act && `${sectionsOf(act)} of the law`, `then ${parts === 1 ? '' : 'part of '}${old}`].filter(Boolean).join(', ')}</small> }))} />
        </Section>
      )}
      {(x.from!.length > 0 || x.to!.length > 0) && (
        <Section title="Where it moved">
          <ul class="rows">
            {x.from!.map((ref) => <li class="flat">{ref[4] ? 'A note here came' : 'Came'} from {usc(ref)}</li>)}
            {/* A number in use today can have held other text before its title was rewritten. */}
            {x.to!.map((ref) => <li class="flat">{ref[4] ? 'A note once printed here' : x.state === 'current' ? 'Text once printed at this number' : 'Its text'} went to {usc(ref)}</li>)}
          </ul>
        </Section>
      )}
      {/* An edition also prints the number of a section that has moved or gone, so the years would mislead there. */}
      {x.years!.length > 0 && (x.state === 'current' || x.state === 'gone') && <Section title="Editions it appears in"><p>{x.years!.map(([a, b]) => (a === b ? a : `${a} to ${b}`)).join(', ')}, among the yearly editions RefSpec holds.</p></Section>}
      <p class="pages">
        {x.prev && <a href={url.record(`usc/${title}-${x.prev.replaceAll(' ', '_')}`)}>Previous: § {x.prev}</a>}
        {x.next && <a href={url.record(`usc/${title}-${x.next.replaceAll(' ', '_')}`)}>Next: § {x.next}</a>}
      </p>
    </>
  );
}

function CodeTitle({ x }: { x: Extra }) {
  const [all, setAll] = useState(false);
  const inForce = x.sections!.filter(([, state]) => state === 'current');
  const shown = all ? x.sections! : inForce.slice(0, 300);
  return (
    <Section title={`${count(inForce.length)} sections in the current Code`}>
      {Boolean(x.chapters?.length) && <details>
        <summary>{many(x.chapters!.length, 'chapter')}</summary>
        <ul class="wrapped">{x.chapters!.map((chapter) => <li>{chapter}</li>)}</ul>
      </details>}
      {Boolean(x.years?.length) && <details>
        <summary>Section counts by edition</summary>
        <ul class="wrapped">{x.years!.map(([year, sections]) => <li>{year} · {many(sections, 'section')}</li>)}</ul>
      </details>}
      <ul class="wrapped">{shown.map(([section, state]) => <li><a class={state === 'current' ? '' : 'gone'} href={url.record(`usc/${x.title}-${section.replaceAll(' ', '_')}`)}>§ {section}</a></li>)}</ul>
      {shown.length < x.sections!.length && <button type="button" class="more" onClick={() => setAll(true)}>Show all {count(x.sections!.length)}, with ones no longer in force</button>}
    </Section>
  );
}

/** A number that a note cites for a law that no longer stands there. */
function Former({ one: [title, first, last, then, moved] }: { one: NonNullable<Extra['former']>[number] }) {
  const cited = `${title} U.S.C. ${last ? `§§ ${first} ${Number(last) - Number(first) === 1 ? 'and' : 'to'} ${last}` : `§ ${first}`}`;
  if (!then) return <p class="below">The U.S. Code had no {cited} when this regulation was written. The section with that number today is newer, so RefSpec does not link it.</p>;
  return <p class="below">In this note, {cited} {last ? 'mean older laws' : 'means an older law'} about {then}. {moved.length > 0 && <>{last ? 'They are' : 'It is'} now {listed(moved.map((key) => <a href={url.record(`usc/${key}`)}>{key.replace('-', ' U.S.C. § ')}</a>), false)}. </>}{last ? 'Other laws have had those numbers' : 'Another law has had that number'} since, so RefSpec does not link {last ? 'them' : 'it'}.</p>;
}

/** The sections that only some kinds of record have. */
export function Details({ item, list, edges, past, ended }: { item: Item; list: List; edges: Edge[]; past: Awaited<ReturnType<typeof history>> | null; ended: boolean }) {
  const x = item.x ?? {};
  const rules = inGroup(edges, 'regulations', 'allows', 'writes');
  const spanned = inGroup(edges, 'spanned');
  const links = (x.urls ?? []).filter(([, href]) => /^https?:\/\//i.test(href.trim()) && URL.canParse(href));
  return (
    <>
      {past && past.events.length > 0 && <Section title="What happened, step by step"><Timeline events={past.events} county={list.slug === 'county'} /></Section>}
      {x.closed && <Section title="How it ended"><p>{x.closed[1]} <a href={x.closed[2]}>See the record</a></p></Section>}
      {x.cite && <p class="quiet">Published at {x.cite}</p>}
      {item.m && <p class="try">MeSH tree numbers {item.m.map((tree) => <code>{tree}</code>)}</p>}
      {x.authority && (
        <Section title="What law allows this regulation">
          {x.authority[1] && <p class="quiet">{x.authority[1]}</p>}
          <Quote text={x.authority[0]} />
          <Says>The Code of Federal Regulations says so, {day(x.authority[3])}</Says>
          {Boolean(x.acts?.length) && <>
            <h3 class="sub">Laws behind those numbers</h3>
            <Rows start={6} rows={inOrder(x.acts!, x.authority[0]).map(([key, name, also, sections], n, all) => ({ key, label: also ? `${name} (${also})` : name, note: <small>It includes {pieces(sections, x.ranges ?? []).slice(0, 4).map((one) => piece(one) + (onward(x.authority![0], one[1] ?? one[0]) ? ' onward' : '')).join(', ')}{pieces(sections, x.ranges ?? []).length > 4 && ' and more of the sections cited'}{sameLawNote(all, key, n)}</small> }))} />
            <Says>The U.S. Code says which law each section is part of. The names come from the House’s index or a RefSpec AI reader</Says>
          </>}
          {x.former?.map((one) => <Former one={one} />)}
          {x.authority[2] && <p class="below">Published at {x.authority[2]}</p>}
        </Section>
      )}
      {list.slug === 'law' && x.act && item.d && <Section title="Its title"><p>{item.d}</p>{mayBeCut(item) && <p class="quiet">GovInfo cuts off some titles of this length, so this one may be incomplete.</p>}<Says>{item.u?.includes('congress.gov') ? 'Congress.gov' : 'GovInfo'} lists it under this title</Says></Section>}
      {list.slug === 'law' && x.sections!.length > 0 && <Section title="Where its text went"><LawPlaces sections={x.sections!} moved={x.moved} unheld={x.unheld} /></Section>}
      {list.slug === 'law' && <Section title="Regulations that lead back to it"><Rests item={item} /></Section>}
      {list.slug === 'usc' && <CodeSection x={x} title={item.k.split('-')[0]} />}
      {list.slug === 'usc-title' && <CodeTitle x={x} />}
      {rules.length > 0 && <Section title={ended && rules[0][0] === 'writes' ? WROTE : GROUPS[rules[0][0]]}><Parts edges={rules} />{rules[0][0] === 'writes' && <Says>{[...new Set(rules.flatMap(([, source]) => source.map(said)))].join('. ')}</Says>}</Section>}
      {spanned.length > 0 && <Section title={GROUPS.spanned} side="They name the first and last section"><Parts edges={spanned} /></Section>}
      {x.behind && x.behind.length > 0 && (
        <Section title="Laws behind its regulations" side="The ones they cite most">
          <Rows rows={x.behind.map(([key, label, parts]) => ({ key, label, note: <small>Cited by {many(parts, 'part')}</small> }))} start={6} />
        </Section>
      )}
      {links.length > 0 && (
        <Section title="Forms and instructions" side={x.urlsTotal && x.urlsTotal > links.length ? `Showing ${count(links.length)} of ${count(x.urlsTotal)}` : undefined}>
          <Preview items={links} label="links">{([title, href]) =>
            <p class="flat"><a href={href.trim()}>{title || new URL(href).hostname}</a></p>}
          </Preview>
          {x.urlsSource && <Says>{x.urlsSource[0]}, {day(x.urlsSource[1])}</Says>}
        </Section>
      )}
      {x.requests && x.requests.length > 0 && (
        <Section title="Requests to collect information">
          <ul class="rows">
            {x.requests.map(([ref, status, done, expires]) => (
              <li class="flat"><a href={`https://www.reginfo.gov/public/do/PRAViewICR?ref_nbr=${ref.replaceAll('-', '')}`}><code>{ref}</code></a><small>{[status, done && `decided ${day(done)}`, expires && `approved through ${day(expires)}`].filter(Boolean).join(', ')}</small></li>
            ))}
          </ul>
        </Section>
      )}
      {(x.fr || x.lcnaf || Boolean(x.codes?.length)) && <Section title="Its codes in other systems">
        <ul class="rows">
          {x.fr && <li class="flat"><code>{x.fr}</code> Federal Register agency ID</li>}
          {x.lcnaf && <li class="flat"><a href={`https://id.loc.gov/authorities/names/${x.lcnaf[0]}`}>{x.lcnaf[0]}</a> Library of Congress Name Authority File
            {x.lcnaf[1] && <> · <a href={`https://www.wikidata.org/wiki/${x.lcnaf[1]}`}>Wikidata {x.lcnaf[1]}</a></>}</li>}
          {x.codes?.map(([system, code]) => <li class="flat"><code>{code}</code> {system}</li>)}
        </ul>
      </Section>}
      {Boolean(x.no?.length) && <details class="below">
        <summary>A similar record that is not a match</summary>
        {x.no!.map(([name, why]) => <p><b>{name}.</b> {why}</p>)}
      </details>}
      {list.slug === 'id' && <Sample x={x} />}
    </>
  );
}

function Sample({ x }: { x: Extra }) {
  return (
    <>
      {x.examples!.length > 0 && <Section title="What it looks like"><p class="try">{x.examples!.map((e) => <code>{e}</code>)}</p>{x.usage && <p class="below">{x.usage}</p>}</Section>}
      {x.pattern && <details class="below"><summary>Identifier pattern</summary><code>{x.pattern}</code></details>}
      <Section title="Check one you have"><SearchBox label="Paste a code or number" action="/code/" go="Check" /></Section>
      {x.sources!.length > 0 && <Section title="Who defines it"><ul class="rows">{x.sources!.map((s) => <li class="flat"><a href={s}>{new URL(s).hostname.replace(/^www\./, '')}</a></li>)}</ul></Section>}
    </>
  );
}

const ruled = (sources: Source[]) => sources.every(([kind]) => kind === 'rule');

/** Matches in other lists, one list at a time, in groups that never mix: what a publisher states to be the same, what
 * a review or a near match adds, and what rests only on a rule, which waits behind a press. Each says who stands behind it. */
function Matches({ edges, own }: { edges: Edge[]; own: number }) {
  const all = inGroup(edges, ...CROSS).flatMap(([group, source, found]) => found.map((n) => ({ group, source, n })));
  const across = all.filter(({ n }) => n[0] !== own);
  if (!across.length) return null;
  const show = (some: typeof across) => (
    <ul class="rows">
      {byTitle(some, ({ n }) => String(n[0])).map(([list, found]) => {
        const sides: [string, string][] = [[manifest.lists[own].publisher, 'this list'], [manifest.lists[Number(list)].publisher, 'the other list']];
        return (
          <li class="flat">
            <small>{manifest.lists[Number(list)].name}</small>
            <Preview items={found}>{({ group, source, n }) => {
              const label = group === 'same' || group === 'close' ? GRADE[group] : matchDirection(group, source);
              return <div><a href={url.record(keyOf(n))}><b>{lined(n[2], keyOf(n))}</b></a> {label && <span class="quiet">{label}</span>}</div>;
            }}</Preview>
            <small>{[...new Set(found.flatMap(({ source }) => source.map((one) => attested(one, sides))))].join('. ')}</small>
          </li>
        );
      })}
    </ul>
  );
  const sided = ({ group }: { group: Group }) => group === 'wider' || group === 'tighter';
  const stated = across.filter((m) => !ruled(m.source) && !sided(m) && m.group !== 'nearby');
  const nearby = across.filter((m) => !ruled(m.source) && m.group === 'nearby');
  const exact: typeof stated = [], weighed: typeof stated = [];
  for (const m of stated) {
    const { group, source } = m;
    (group === 'same' && source.some(([kind]) => kind === 'stated') ? exact : weighed).push(m);
  }
  const uneven = across.filter((m) => !ruled(m.source) && sided(m));
  const guessed = across.filter(({ source }) => ruled(source));
  const ways = new Set(uneven.map(({ group, source }) => matchDirection(group, source)));
  const way = (ways.size === 1 && [...ways][0]) || 'broader or narrower';
  const unevenLabel = many(uneven.length, `${way} match`, `${way} matches`);
  return (
    <Section title="What other lists call it">
      {exact.length > 0 && <div class="tier"><h3 class="sub">Stated by a publisher as the same</h3>{show(exact)}</div>}
      {weighed.length > 0 && <div class="tier weighed"><h3 class="sub">Reviewed, related or nearly the same</h3>{show(weighed)}</div>}
      {nearby.length > 0 && <details open={!stated.length && nearby.length < 13}><summary>Show {many(nearby.length, 'related idea')}</summary>{show(nearby)}</details>}
      {uneven.length > 0 && <details><summary>Show {unevenLabel}</summary>{show(uneven)}</details>}
      {guessed.length > 0 && <details class="tier words"><summary>Show {many(guessed.length, 'likely match', 'likely matches')}, not stated by either publisher</summary>{show(guessed)}</details>}
    </Section>
  );
}

const ELSEWHERE: Group[] = ['regulations', 'allows', 'spanned', 'writes'];

function Web({ item, edges }: { item: Item; edges: Edge[] }) {
  const viaSam = samBridge(item);
  const groups = new Map<string, Edge[]>();
  for (const edge of edges) {
    const [group, , found] = edge;
    const near = CROSS.includes(group) ? found.filter(([l]) => l === item.l) : ELSEWHERE.includes(group) ? [] : found;
    if (near.length) groups.set(GROUPS[group], [...(groups.get(GROUPS[group]) ?? []), [group, edge[1], near]]);
  }
  const key = `${manifest.lists[item.l].slug}/${item.k}`;
  const [map, setMap] = useState(() => matchMedia('(min-width:821px)').matches);
  const mapped = nearOf(item).length > 0;
  if (!mapped) return null;
  return (
    <Section title="What it connects to">
      <p class="tags">
        {groups.size > 0 && <><button type="button" class="tag" aria-pressed={!map} onClick={() => setMap(false)}>List</button><button type="button" class="tag" aria-pressed={map} onClick={() => setMap(true)}>Map</button></>}
        {!groups.size && !map && <button type="button" class="tag" onClick={() => setMap(true)}>Show the map</button>}
        <a class="tag" href={url.connect(key)}>Connect it to something else</a>
      </p>
      {map ? <LinkMap item={item} start={key} key={key} /> : groups.size > 0 && <div class="web">
        <p class="web-here"><small>You are here</small>{lined(item.n, key)}</p>
        <ul class="web-lines">
          {[...groups].map(([title, sets]) => (
            <li>
              <h3>{title}</h3>
              {sets[0][0] === 'cites' || sets[0][0] === 'citedby' ? <small class="by">{CITING[manifest.lists[item.l].slug]}</small> : null}
              {sets.map(([group, source, found]) => (
                <>
                  <Rows rows={found.map((n) => ({
                    key: keyOf(n), label: lined(n[2], keyOf(n)), code: n[3],
                    note: viaSam(group, source, n[1]) && <small>via SAM.gov</small>,
                  }))} start={5} />
                  <small class="by">{source.map(said).join('. ')}</small>
                </>
              ))}
            </li>
          ))}
        </ul>
      </div>}
    </Section>
  );
}

function OtherNames({ item, slug }: { item: Item; slug: string }) {
  const x = item.x ?? {};
  const { agency, section, laws } = namesFor(slug, x.names);
  const listed = new Set(laws.map(([name]) => name));
  const other = (item.a ?? []).filter(([name]) => !listed.has(name));
  return (
    <>
      {agency.length > 0 && <Section title="Other names that lead here">
        <Preview items={agency}>{([name, relation, why, citations]) => (
          <details>
            <summary>{name} <small>{relation === 'partOf' ? 'Part of this agency' : relation === 'same' ? 'Same agency' : 'Other name'}</small></summary>
            <p>{why}</p>
            {citations.map(([label, href]) => <p><a href={href}>{label}</a></p>)}
          </details>
        )}</Preview>
      </Section>}
      {section.length > 0 && <Section title="Popular names of laws listed here">
        <Preview items={section}>{([name, key]) => <p class="flat"><a href={url.record(key)}>{name}</a></p>}</Preview>
      </Section>}
      {laws.length > 0 && <Section title="Names the House lists for this law or its parts">
        <Preview items={laws}>{([name, places, cite]) => (
          <div class="flat">{lined(name, `${slug}/`)}
            {cite && <small>From {cite[0]} Stat. {cite[1]}</small>}
            {places.length > 0 && <small>{places.map(([title, section]) => `${title} U.S.C. § ${section}`).join(', ')}</small>}
          </div>
        )}</Preview>
      </Section>}
      {other.length > 0 && <Section title={x.requests ? 'Forms and other titles' : 'Also called'}>
        <Preview items={other}>{([name, lang]) => <div class="flat" lang={lang}>{lined(name, `${slug}/`)}{lang && <small lang="en">{language(lang)}</small>}</div>}</Preview>
      </Section>}
    </>
  );
}

function IdeaLinks({ item }: { item: Item }) {
  const ideas = useLoad(() => ideasFor(item), [item]);
  return <Wait on={ideas}>{(found) => found.map(({ idea, member, bridge }) => {
    const how = member[3];
    const link = <a href={url.idea(idea.k)}>Explore the idea “{idea.n}”</a>;
    // Shared words say nothing about meaning, so this link waits behind its own warning.
    if (how === 'words') return <details class="tier words"><summary>{WORDS_ONLY} <span class="quiet">(the idea “{idea.n}”)</span></summary><p class="try">{link}</p></details>;
    return <p class="try">{link}{how === 'close' && GRADE.close}{(how === 'same' || how === 'derived_2hop') && GRADE.same}
      {how === 'derived_2hop' && bridge && <small>via <a href={url.record(bridge[0])}>{bridge[1]}</a></small>}</p>;
  })}</Wait>;
}

export function formStatus(x: Extra, date: string) {
  const request = x.requests?.[0];
  const expires = request?.[3];
  const over = Boolean(x.pastApprovalDate || (expires && expires < date));
  const active = request?.[1] === 'Active';
  const inventory = x.in2001 && request && (active && !over ? 'Active · Also listed in 2001' : 'Also listed in the 2001 inventory');
  return { over, inventory, past: active && over };
}

function FormHistory({ x, date, edges }: { x: Extra; date: string; edges: Edge[] }) {
  const { inventory, past } = formStatus(x, date);
  const agency = inGroup(edges, 'runby')[0]?.[2][0];
  const status = useLoad(async () => agency && (await record(keyOf(agency)))?.s, [agency]);
  return <div class="try">
    {inventory && <span class="badge">{inventory}</span>}
    {past && <span class="badge">Listed as active after the approval date passed</span>}
    {status.state === 'ready' && status.value && <span class="badge">Historical agency · {status.value}</span>}
  </div>;
}

/** Whether an agency ended, or for a regulation, whether every agency named as its writer did. */
async function writerEnded(item: Item): Promise<boolean> {
  if (manifest.lists[item.l].slug !== 'cfr') return hasEnded(item);
  const found = inGroup(edgesOf(item), 'writtenby').flatMap(([, , all]) => all);
  const known = found.filter(([n]) => manifest.lists[n].slug === 'agency');
  const writers = await Promise.all((known.length ? known : found).map((n) => record(keyOf(n))));
  return writers.length > 0 && (await Promise.all(writers.map((one) => one && hasEnded(one)))).every(Boolean);
}

export function Record({ id }: { id: string }) {
  const found = useLoad(async () => {
    const item = await record(id);
    return item && { item, past: item.x?.events?.length ? await history(item) : null, ended: await writerEnded(item) };
  }, [id]);
  useTitle(found.state === 'ready' ? (found.value ? lined(found.value.item.n, `${manifest.lists[found.value.item.l].slug}/${found.value.item.k}`) : 'Record not found') : '');
  return (
    <Wait on={found}>
      {(value): ComponentChildren => {
        if (!value) return <><h1>There is no record at this address</h1><p>It may have been replaced since the link was made. Search for it by name.</p><SearchBox label="Name, code or subject" /></>;
        const { item, past, ended } = value;
        const list = manifest.lists[item.l];
        const edges = edgesOf(item);
        const name = lined(item.n, `${list.slug}/${item.k}`);
        const { content, usesDescription } = answerFor({ item, list, edges, past, ended });
        // An agency of today opens with what it does. One that ended or changed opens with that.
        const lead = list.slug === 'agency' && !item.s && item.d ? purpose(item.d) : '';
        const answer = list.slug === 'agency' && usesDescription ? null : content;
        const house = list.slug === 'cfr' && !item.x?.gone && lineOn(item.k);
        const told = (usesDescription && list.slug !== 'agency') || Boolean(list.slug === 'law' && item.x?.act && item.d);
        return (
          <>
            <div class="rec">
              <p class="kind"><Icon name={list.collection} /><a href={url.list(list.slug)}>{list.name}</a></p>
              <h1 class={wideHeading(name) ? 'wide' : name.length > 60 ? 'long' : ''} lang={item.g}>{name}</h1>
              {((item.c && item.c !== item.n) || item.p || item.s) && (
                <p class="try">{item.c && item.c !== item.n && <code>{item.c}</code>}{item.p && <span>{item.p}</span>}{item.s && <span>{item.s}</span>}</p>
              )}
              {lead && <><p class="state">{lead}</p><Says>The {list.publisher} describes it this way</Says></>}
              {house && <><p class="state">{house.says}</p><Says>One thing in this regulation, in RefSpec’s words. See {house.rule}</Says></>}
              {answer ? <p class="state">{answer}</p> : !lead && !item.d && <p class="quiet">{list.about.split(' ')[0] === list.name.split(' ')[0] ? list.about : `${list.name}: ${list.about}`}</p>}
              {/* A vacant number has no text, and the Archives print a year's orders as one table of titles. */}
              {item.u && ['laws', 'regulations'].includes(list.collection) && item.x?.state !== 'vacant' && <p class="try"><a href={item.u}>{list.slug === 'eo' ? 'See its entry' : 'Read it'} at {new URL(item.u).hostname.replace(/^www\./, '')}</a></p>}
              {rulesSaid(edges)}
              {['subjects', 'world'].includes(list.collection) && <IdeaLinks item={item} />}
              {list.slug === 'omb-form' && item.x && <FormHistory x={item.x} date={list.date} edges={edges} />}
              {list.slug === 'agency' && item.s && inGroup(edges, 'forms').length > 0 && <span class="badge">Historical forms</span>}
            </div>
            <Details item={item} list={list} edges={edges} past={past} ended={ended} />
            <Matches edges={edges} own={item.l} />
            <Web item={item} edges={edges} />
            <OtherNames item={item} slug={list.slug} />
            {item.d && !told && <Section title={list.slug === 'agency' ? `How the ${list.publisher} describes it` : 'About it'}><p>{item.d}</p></Section>}
            {item.o && <Section title="Scope note">{item.o.map((note) => <p>{note}</p>)}</Section>}
            <Section title="Where this comes from"><ListFacts list={list} uri={item.u} /></Section>
          </>
        );
      }}
    </Wait>
  );
}

function rulesSaid(edges: Edge[]) {
  const first = inGroup(edges, 'regulations')[0];
  return first && <Says>{said(first[1][0])}</Says>;
}
