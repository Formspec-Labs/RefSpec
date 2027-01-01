import { useEffect, useState } from 'preact/hooks';
import { connect, isAct, linkOf, namedAuthorities, offers, openers, shares, slugOf, suggest, watchLivePaths, type Answer, type End, type Near, type Offer, type Way } from './connect.ts';
import { listOf, manifest, record } from './data.ts';
import { explorerKeyForDataset } from './ddkLive.ts';
import type { LiveGraphHop, LiveGraphPath } from './fastGraph.ts';
import { drainColdShardBytes, trackAction } from './telemetry.ts';
import { Kind, lined, Rows, Section, url, useLoad, useTitle, Wait, type Line } from './ui.tsx';
import { capital, count, day, KINDS, many, ONLY_FIRST, said, tie } from './words.ts';

const TRY: [a: string, b: string, name: string, why: string][] = [
  ['agency/agriculture-department', 'fr-topic/019fc4eb-9000-7cd1-98ad-88997d70d704', 'The Agriculture Department and fire prevention', 'A bear with a hat has his own regulation'],
  ['agency/national-aeronautics-and-space-administration', 'fr-topic/019fc4eb-9000-7cae-bbe0-06f1e190bee5', 'NASA and animal welfare', 'Not only people have flown'],
  ['agency/food-and-drug-administration', 'fr-topic/019fc4eb-9000-7ef8-9928-1063404b7ccf', 'The FDA and airlines', 'Someone has to check the water on board'],
  ['law/111-148', 'fr-topic/019fc4eb-9000-78b8-ab06-2462919a72c4', 'Obamacare and health insurance', 'The close tie you would expect'],
  ['agency/environmental-protection-agency', 'law/95-217', 'The EPA and the Clean Water Act of 1977', '106 regulations; 30 cite it directly'],
  ['agency/minerals-management-service', 'agency/marine-minerals-administration', 'An agency that closed and one open today', 'Three changes apart'],
];

const kindOf = (key: string) => KINDS[slugOf(key)] ?? listOf(key).name;

const inCommon = (n: number) => (n ? `${many(n, 'regulation')} in common` : 'No regulation in common');

/** What to pick before anything is typed. */
function Ideas({ other, to }: { other: string; to: (key: string) => string }) {
  const found = useLoad(async () => (other ? offers(other) : { strong: await openers(), odd: [] }), [other]);
  const list = (title: string, some: Offer[], note: (offer: Offer) => string) => some.length > 0 && (
    <>
      <h3 class="sub">{title}</h3>
      <ul class="rows">{some.map((offer) => <li><a class="row" href={to(offer.key)}><b>{lined(offer.name, offer.key)}</b><small>{kindOf(offer.key)}. {note(offer)}</small></a></li>)}</ul>
    </>
  );
  return (
    <Wait on={found}>
      {({ strong, odd }) => (
        <>
          {list(other ? 'Strongest ties' : 'Leads to the most regulations', strong, ({ count: n }) => (other ? inCommon(n) : many(n, 'regulation')))}
          {list('Surprising ties', odd, ({ through, home }) => `${home ? `Mostly ${home}. ` : ''}Tied by “${through}”`)}
          {!strong.length && !odd.length && <p class="quiet">Type a name to find the other one.</p>}
        </>
      )}
    </Wait>
  );
}

/** Finds one of the two records. Each match is a link to the page with that record filled in. */
function Finder({ name, to, other }: { name: string; to: (key: string) => string; other: string }) {
  const [open, setOpen] = useState(Boolean(other));
  const [text, setText] = useState('');
  const [asked, ask] = useState('');
  useEffect(() => {
    const wait = setTimeout(() => ask(text.trim()), 250);
    return () => clearTimeout(wait);
  }, [text]);
  const found = useLoad(async () => {
    if (asked.length < 2) return null;
    const all = await suggest(asked);
    const ties = other ? await shares(other, all.map((t) => `${manifest.lists[t.list].slug}/${t.local}`)) : [];
    return all.map((t, i) => ({ ...t, ties: ties[i] }));
  }, [asked, other]);
  return (
    <div class="pick">
      <form role="search" onSubmit={(e) => { e.preventDefault(); ask(text.trim()); }}>
        <input type="search" value={text} onFocus={() => setOpen(true)} onInput={(e) => setText(e.currentTarget.value)} autocomplete="off" autocapitalize="off" spellcheck={false} aria-label={name} placeholder={name} />
      </form>
      <div aria-live="polite">
        {asked.length < 2 && open && <div class="below"><Ideas other={other} to={to} /></div>}
        {asked.length > 1 && (
          <Wait on={found}>
            {(all) => all && (all.length ? (
              <ul class="rows">
                {all.map((t) => (
                  <li><a class="row" href={to(`${manifest.lists[t.list].slug}/${t.local}`)}><b>{lined(t.label, `${manifest.lists[t.list].slug}/${t.local}`)}</b><Kind list={manifest.lists[t.list]} more={t.status} />{t.ties !== undefined && <small>{inCommon(t.ties)}</small>}</a></li>
                ))}
              </ul>
            ) : <p class="note stop">Nothing here matches “{asked}”.</p>)}
          </Wait>
        )}
      </div>
    </div>
  );
}

function Picked({ id, change }: { id: string; change: string }) {
  const found = useLoad(() => record(id), [id]);
  return (
    <div class="pick got">
      <small>{listOf(id) ? kindOf(id) : ''}</small>
      <b>{found.state === 'ready' ? (found.value ? lined(found.value.n, id) : 'No record at this address') : 'Loading'}</b>
      <a href={change}>Change<span class="sr"> this one</span></a>
    </div>
  );
}

function ChainNode({ id, label, end }: { id: string; label: string; end: boolean }) {
  return <li class={end ? 'node here' : 'node'}><small>{kindOf(id)}</small><a href={url.record(id)}>{lined(label, id)}</a></li>;
}

/** The chain itself, each link with the words of whoever states it. */
function Chain({ way, answer }: { way: Way; answer: Answer }) {
  const { chain } = way;
  const links = useLoad(() => Promise.all(chain.slice(1).map((key, n) => linkOf(chain[n], key))), [chain.join()]);
  return (
    <Wait on={links}>
      {(all) => (
        <ol class={chain.length > 3 ? 'strand down' : 'strand'}>
          {chain.map((key, n) => <>{n > 0 && <li class="tie">{all[n - 1] && <><b>{tie(all[n - 1]!.link, all[n - 1]!.ended)}</b>{source(all[n - 1]!)}</>}</li>}<ChainNode id={key} label={answer.names.get(key) ?? key} end={!n || n === chain.length - 1} /></>)}
        </ol>
      )}
    </Wait>
  );
}

function source({ sources, event, act, old, parts }: Near) {
  if (event) return <>{day(event.date)}{event.records.slice(0, 1).map(([cite, href]) => <>. <a href={href}>{cite.length > 50 ? cite.split(/, | \(/)[0] : cite}</a></>)}</>;
  return <>{act && `Section ${act} of the law. `}{old && `It was ${parts === 1 ? '' : 'part of '}${old} until the title was rewritten. `}{sources.map(said).join('. ')}</>;
}

function associatedAgency({ through }: End) {
  return through?.link === 'runby' || through?.link === 'holders' ? through : undefined;
}

/** Name the agency when its regulations or history supply the connection. */
const nameOf = (end: End) => {
  const agency = associatedAgency(end);
  const key = agency?.key ?? end.key;
  const name = lined(agency?.name ?? end.item.n, key);
  const the = slugOf(key) === 'agency' ? !/^(The|U\.S\. Codification)/.test(name) : slugOf(key) === 'law' && /\b(Act|Amendments|Code|Reform)\b/.test(name) && !/^(The|An) |’s |'s /.test(name);
  return the ? `the ${name}` : name;
};
/** A regulation cites a Code section or an order. It leads back to a law that changed the section, unless it cites the law itself. */
const verb = (ends: End[], n: number, direct: boolean) => {
  const cites = direct || ends.every(({ at }) => slugOf(at) !== 'law');
  return `${cites ? 'cite' : 'lead'}${n === 1 ? 's' : ''}${cites ? '' : ' back to'}`;
};
/** What a regulation does with one of the two, after "regulations that". */
const does = (end: End, name: string, n: number, direct: boolean) => {
  const { at } = end;
  switch (slugOf(at)) {
    case 'agency': case 'ecfr-agency': return `${name} writes`;
    case 'fr-topic': return `${n === 1 ? 'is' : 'are'} filed under “${name}”`;
    default: return `${verb([end], n, direct)} ${name}`;
  }
};
const isAgency = ({ at }: End) => /agency$/.test(slugOf(at));

/** The records of a chain that are neither of the two, nor another list's name for one. */
function between({ chain }: Way, { a, b }: Answer) {
  const start = Math.max(0, chain.indexOf(a.at));
  const end = chain.lastIndexOf(b.at);
  return [...new Set(chain.slice(start + 1, end < 0 ? -1 : end))];
}

/** How a law ties to a Code section. A name that the House lists for a section did not write it. */
const tied = (laws: End[], who: string) => (laws.every(({ at }) => isAct(at)) ? `that ${who} wrote or changed` : 'that the name stands for');

/** The answer in a sentence. */
function told(answer: Answer, named: Set<string>): string {
  const { a, b, found, names } = answer;
  const [x, y] = isAgency(b) && !isAgency(a) ? [b, a] : [a, b];
  const [one, other] = [x, y].map((end) => slugOf(end.at) === 'fr-topic' && end.through ? end.through.name : nameOf(end));
  const usesAssociatedAgency = Boolean(associatedAgency(a) || associatedAgency(b));
  if (named.size) {
    if (slugOf(a.key) === 'law' || slugOf(b.key) === 'law') {
      return `The regulation cites ${many(named.size, 'U.S. Code section')} ${tied([a, b].filter((end) => slugOf(end.key) === 'law'), 'the law')}.`;
    }
    return `The regulations share ${many(named.size, 'named authority', 'named authorities')}.`;
  }
  switch (found.kind) {
    case 'direct': return found.ways[0].chain.length > 2 ? 'Through the matches shown below.' : 'Directly.';
    case 'changes': {
      const steps = found.ways[0].chain.length - 1 - Number(Boolean(a.through)) - Number(Boolean(b.through));
      if (usesAssociatedAgency && steps > 0) return `Agency history connects ${one} and ${other} in ${many(steps, 'step')}.`;
      return steps === 1 ? 'One came from the other.' : `One led to the other in ${steps} steps.`;
    }
    case 'inside': return `${lined(names.get(found.inner)!, found.inner)} is part of ${lined(names.get(found.outer)!, found.outer)}.`;
    case 'shared': {
      const mid = between(found.ways[0], answer)[0];
      if (usesAssociatedAgency) return found.ways.length === 1
        ? `The connection goes through ${lined(names.get(mid)!, mid)}.`
        : `The connection goes through ${count(found.ways.length)} shared records.`;
      return found.ways.length === 1 ? `They share one thing: ${lined(names.get(mid)!, mid)}.` : `They share ${count(found.ways.length)} things.`;
    }
    case 'range': return 'Only loosely.';
    case 'none': return 'No link found in the lists.';
  }
  const n = found.ways.length;
  const own = [x, y].find((end) => slugOf(end.at) === 'cfr');
  if (own) return `Through ${many(n, isAgency(x) ? 'office' : 'U.S. Code section')}.`;
  const rules = many(n, 'regulation');
  const direct = found.kind === 'regulations' && found.cited === n;
  if (isAgency(x) && isAgency(y)) return `${usesAssociatedAgency ? `${one} and ${other}` : 'They'} ${x.ended || y.ended ? 'wrote' : 'write'} ${rules} together.`;
  if (isAgency(x)) return `${one} ${x.ended ? 'wrote' : 'writes'} ${rules} that ${does(y, other, n, direct)}.`;
  if (slugOf(x.at) === slugOf(y.at) && slugOf(x.at) === 'fr-topic') return `${rules} ${n === 1 ? 'is' : 'are'} filed under both.`;
  if (slugOf(x.at) !== 'fr-topic' && slugOf(y.at) !== 'fr-topic') return `${rules} ${verb([x, y], n, direct)} both.`;
  const [topic, law] = slugOf(x.at) === 'fr-topic' ? [one, other] : [other, one];
  return `${rules} on “${topic}” ${verb([x, y], n, direct)} ${law}.`;
}

/** What the sentence leaves out: offices and Code sections on the way. */
function Fine({ answer }: { answer: Answer }) {
  const { a, b, found } = answer;
  if (found.kind === 'range') return <p class="lead below">{many(new Set(found.ways.map((way) => way.part)).size, 'regulation')} may lead back to {[a, b].filter((end) => ['law', 'usc', 'eo'].includes(slugOf(end.at))).map(nameOf).join(' and ')}, but the sources do not settle it. The regulation cites a range of U.S. Code sections without naming each one, or the law’s old section was split up or partly repealed when its title was rewritten.</p>;
  if (found.kind !== 'regulations' || [a, b].some((end) => slugOf(end.at) === 'cfr')) return null;
  const { ways, cited } = found;
  const through = ways.length - cited;
  const laws = [a, b].filter((end) => slugOf(end.at) === 'law');
  const offices = ways.some((way) => between(way, answer).some((key) => /agency$/.test(slugOf(key))));
  const law = laws.length > 1 ? 'one of the laws' : 'the law';
  return (
    <p class="lead below">
      {through > 0 && laws.length > 0 && (cited ? `${count(cited)} ${cited === 1 ? 'cites' : 'cite'} ${laws.length > 1 ? 'both laws' : 'the law'} itself. ${through === 1 ? 'The other cites' : `The other ${count(through)} cite`} a U.S. Code section ${tied(laws, law)}.` : `${through === 1 ? 'It cites a U.S. Code section' : 'They cite U.S. Code sections'} ${tied(laws, law)}.`)}
      {offices && ' This counts the offices inside the agency.'}
    </p>
  );
}

/** Each other way as a row: the regulation or record in the middle, and what it goes through. */
function Others({ ways, answer, named }: { ways: Way[]; answer: Answer; named: Set<string> }) {
  const { names, found } = answer;
  const ranges = found.kind === 'range' && new Set([answer.a, answer.b].flatMap((end) =>
    end.near.filter((edge) => edge.link === 'spans').map((edge) => edge.key)));
  const rows = ways.map((way): Line => {
    const middle = between(way, answer);
    const main = way.part && middle.includes(way.part) ? way.part : middle[0];
    const rest = middle.filter((key) => key !== main);
    const cfr = slugOf(main) === 'cfr' && main.slice(4).split(/-(.*)/);
    return {
      key: main, label: names.get(main) ?? main, code: cfr ? `${cfr[0]} CFR ${cfr[1]}` : null,
      note: named.has(main) ? <small>Named authority · {kindOf(main)}</small>
        : ranges && ranges.has(main) ? <small>Inside a cited range</small>
        : rest.length > 0 ? <small>Through {rest.map((key) => names.get(key)).join(' and ')}</small>
        : found.kind === 'shared' && <small>{kindOf(main)}</small>,
    };
  });
  return <Rows rows={rows} start={10} />;
}

const plain = (end: End, common: string[]) => (slugOf(end.at) === 'law' ? `No regulation here cites ${nameOf(end)} or ${common.length ? 'another' : 'a'} U.S. Code section ${isAct(end.at) ? 'that it wrote or changed' : 'that it names'}.`
  : slugOf(end.at) === 'agency' ? `${capital(nameOf(end))} writes no regulation today.` : `No regulation here leads to ${nameOf(end)}.`);

/** Many departments cite these sections, so the finder leaves them out, and has to say so. */
function Common({ end, places }: { end: End; places: string[] }) {
  if (!places.length) return null;
  return <p>{capital(lined(places.length === 1 ? 'a U.S. Code section' : many(places.length, 'U.S. Code section')))} that {nameOf(end)} wrote or changed {places.length === 1 ? 'is' : 'are'} left out, because so many departments cite {places.length === 1 ? 'it' : 'them'} that sharing one says little: {places.map((key, i) => <>{i > 0 && ', '}<a href={url.record(key)}>{key.slice(4).replace('-', ' U.S.C. § ')}</a></>)}.</p>;
}

function Nothing({ answer: { a, b, found } }: { answer: Answer }) {
  if (found.kind !== 'none') return null;
  const empty = [a, b].flatMap((end, n) => (found.counts[n] ? [] : [plain(end, found.common[n])]));
  return (
    <div class="note stop">
      {[a, b].map((end, n) => <Common end={end} places={found.common[n]} />)}
      {empty.length ? empty.map((line) => <p>{line}</p>)
        : <p>{count(found.counts[0])} {found.counts[0] === 1 ? 'regulation leads' : 'regulations lead'} to {nameOf(a)}, and {count(found.counts[1])} to {nameOf(b)}. None of them leads to both.</p>}
      {found.latest.map((all, n) => all.length > 0 && (
        <p>{associatedAgency(n ? b : a) ? `${capital(nameOf(n ? b : a))} handed work over to ` : 'Its work went to '}{all.length > 1 ? 'others that write regulations today. Ask about one of them instead:' : 'another agency that writes regulations today. Ask about it instead:'} {all.map(([key, name], i) => <>{i > 0 && ', '}<a href={n ? url.connect(a.key, key) : url.connect(key, b.key)}>{name}</a></>)}.</p>
      ))}
      {[a, b].some(({ at }) => slugOf(at) === 'law' || slugOf(at) === 'usc') && <p>A regulation may still rest on {[a, b].every(({ at }) => ['law', 'usc'].includes(slugOf(at))) ? 'both' : [a, b].some(({ at }) => slugOf(at) === 'law') ? 'this law' : 'this section'}. {ONLY_FIRST}</p>}
      <p>The lists show direct links and shared records. Longer chains can connect almost any two records.</p>
    </div>
  );
}

// The field in each catalog relationship identifies which way the link runs.
const HOPS: Record<string, [out: string, incoming: string]> = {
  'agency-projection:org': ['is a code for', 'uses the code'],
  'agency-registry-organizations:parent': ['is part of', 'includes'],
  'cfr-part-agencies:agency': ['names the agency', 'appears in'],
  'cfr-part-agencies:cfr_title-cfr_part': ['covers', 'has an agency listed in'],
  'cfr-part-authorities:cfr_title-cfr_part': ['belongs to', 'has an authority entry in'],
  'law-code-sections:law': ['identifies the law', 'appears in'],
  'law-code-sections:title-section': ['identifies the section', 'appears in'],
};

function LiveStep({ hop, answer, end }: { hop: LiveGraphHop; answer: Answer; end: boolean }) {
  const { target, direction, edgeId } = hop;
  const [source, field] = edgeId.replace(/^urn:refspec:rel:/, '').split(':');
  const labels = HOPS[`${source}:${field}`];
  const link = labels && direction !== 'both' ? labels[direction === 'out' ? 0 : 1] : 'links to';
  const mapped = !target.external && explorerKeyForDataset(target.dataset, { key: target.key }, null);
  const tie = <li class="tie"><b>{link}</b></li>;
  if (!mapped || !listOf(mapped.key)) {
    return <>{tie}<li class="node"><small>{target.dataset.replaceAll('-', ' ')}</small><b>{target.key.join(' · ')}</b></li></>;
  }
  const { key, listSlug } = mapped;
  const [number, part] = target.key;
  const label = answer.names.get(key) ?? (listSlug === 'cfr' ? `${number} CFR ${part}`
    : listSlug === 'usc' ? `${number} U.S.C. § ${part}` : key.slice(listSlug.length + 1).replaceAll('-', ' '));
  return <>{tie}<ChainNode id={key} label={label} end={end} /></>;
}

function LiveGraphPaths({ answer }: { answer: Answer }) {
  const { a, b, found } = answer;
  const [{ paths, note }, show] = useState<{ paths: LiveGraphPath[]; note?: string }>({ paths: [] });
  useEffect(() => watchLivePaths(a.key, b.key, found.kind, (routes, left) => show({ paths: routes, note: left })), [a.key, b.key, found.kind]);
  // A search that was cut short says so, and does not pass for one that found nothing.
  const open = note && <p class="quiet below">{note}</p>;
  if (!paths.length) return open || null;
  return (
    <Section title="Live catalog graph" side="These links show how catalog records connect. They do not establish legal authority.">
      {paths.map(({ hops }) => (
        <div class="below">
          <ol class={hops.length > 2 ? 'strand down' : 'strand'}>
            <ChainNode id={a.key} label={a.item.n} end />
            {hops.map((hop, i) => <LiveStep hop={hop} answer={answer} end={i === hops.length - 1} />)}
          </ol>
        </div>
      ))}
      {open}
    </Section>
  );
}

export function ConnectionSummary({ answer, named }: { answer: Answer; named: Set<string> }) {
  return <>
    <h2>{capital(told(answer, named))}</h2>
    {[answer.a, answer.b].map((end) => {
      const agency = associatedAgency(end);
      if (!agency) return null;
      const name = lined(agency.name, agency.key);
      return <p class="lead below" key={end.key}>{agency.link === 'runby'
        ? `Form filed by ${name}.`
        : `Fiscal account code associated with ${name} (shared code does not establish program administration).`}</p>;
    })}
  </>;
}

function Result({ answer }: { answer: Answer }) {
  const { found } = answer;
  const named = namedAuthorities(answer);
  const ways = found.kind === 'none' ? [] : found.ways;
  return (
    <>
      <ConnectionSummary answer={answer} named={named} />
      <Fine answer={answer} />
      <Nothing answer={answer} />
      {ways.length > 0 && <div class="below"><Chain way={ways[0]} answer={answer} /></div>}
      {ways.length > 1 && <Section title={found.kind !== 'shared' ? 'Everything that ties them' : 'What they share'} side="The closest ties come first"><Others ways={ways} answer={answer} named={named} /></Section>}
      <LiveGraphPaths answer={answer} />
    </>
  );
}

export function Connect({ a, b }: { a: string; b: string }) {
  useTitle('How are these two connected?');
  const found = useLoad(async (isCurrent) => {
    if (!a || !b || a === b) return null;
    drainColdShardBytes();
    const started = performance.now();
    const answer = await connect(a, b);
    if (isCurrent()) {
      const result_count = answer && answer.found.kind !== 'none' ? answer.found.ways.length : 0;
      trackAction({
        surface: 'connect',
        route_template: '/connect/',
        action_name: 'connect_solve',
        engine_path: 'connect-static',
        item_id: answer ? answer.found.kind : 'missing',
        status: answer ? (answer.found.kind === 'none' ? 'zero' : 'ok') : 'missing',
        result_count,
        bytes: drainColdShardBytes(),
        latency_ms: Math.round(performance.now() - started),
      });
    }
    return answer;
  }, [a, b]);
  const without = (key: string) => (key ? url.connect('', key).replace('a=&', '') : '/connect/');
  return (
    <>
      <h1>How are these two connected?</h1>
      <div class="picks">
        {a ? <Picked id={a} change={without(b)} /> : <Finder name="First: an agency, law, rule or subject" to={(key) => url.connect(key, b)} other={b} />}
        {b ? <Picked id={b} change={url.connect(a)} /> : <Finder name={a ? 'Second: what to connect it to' : 'Second: anything else'} to={(key) => (a ? url.connect(a, key) : without(key))} other={a} />}
      </div>
      {a && b ? (
        a === b ? <h2>Those are the same record. Change one.</h2>
          : <div aria-live="polite"><Wait on={found}>{(answer) => (answer ? <Result answer={answer} key={a + b} /> : <p class="note stop">One of these records is no longer here. Change it and try again.</p>)}</Wait></div>
      ) : !a && !b && (
        <>
          <h2>Try one of these</h2>
          <ul class="rows">{TRY.map(([one, other, name, why]) => <li><a class="row" href={url.connect(one, other)}><b>{name}</b><small>{why}</small></a></li>)}</ul>
        </>
      )}
    </>
  );
}
