import { history, listNumber, manifest, record, results, type AgencyEvent, type Ref } from './data.ts';
import { House } from './house.tsx';
import { paths } from './ideas.ts';
import { Collections, Questions, SearchBox, Section, url, useLoad, useTitle, Wait } from './ui.tsx';
import { count, day, ENTRIES, many } from './words.ts';

const EXAMPLE = 'agency/immigration-and-naturalization-service';
const on = (date: string) => `on ${day(date)}`.replaceAll(' ', '\u00a0');

const Names = ({ refs }: { refs: Ref[] }) => <>{refs.map(([key, name]) => <a href={url.record(key)}>{name}</a>)}</>;

function Story({ events, start }: { events: AgencyEvent[]; start: Ref }) {
  return (
    <ul class="strand">
      <li class="node here"><Names refs={[start]} /></li>
      {events.map((event) => (
        <>
          <li class="tie">{event.open ? `began to hand over ${on(event.date)} to` : event.became ? `became ${on(event.date)}` : `handed over ${on(event.date)} to${event.renamedSince ? ' what is now' : ''}`}</li>
          <li class="node"><Names refs={results(event)} /></li>
        </>
      ))}
    </ul>
  );
}

/** What the site holds and what it can be asked, before anyone has to type. Each count is read from the lists and
 * leads to what it counts. A list that this build left out is not shown. */
function Scope() {
  const size = (slug: string) => manifest.lists[listNumber(slug)]?.count ?? 0;
  const codes = manifest.lists.filter((list) => list.collection === 'codes').reduce((sum, list) => sum + list.count, 0);
  const kinds: [kind: string, counts: [href: string, n: number, one: string, more?: string][]][] = [
    ['Agencies', [[url.list('agency'), size('agency'), 'agency', 'agencies']]],
    ['Laws & U.S. Code', [[url.list('law'), size('law'), 'law'], [url.list('usc'), size('usc'), 'section']]],
    ['Federal Regulations', [[url.list('cfr'), size('cfr'), 'CFR part']]],
    ['Subjects & Codes', [[url.list('fr-topic'), size('fr-topic'), 'subject'], ['/lists/?in=codes', codes, 'code']]],
  ];
  return (
    <div class="scope">
      <ul class="kinds">
        {kinds.map(([kind, counts]) => (
          <li><b>{kind}</b>{counts.filter(([, n]) => n > 0).map(([href, n, one, more]) => <a href={href}>{many(n, one, more)}</a>)}</li>
        ))}
      </ul>
      <p class="over">Questions it can answer</p>
      <ul class="rows">{ENTRIES.map(([ask, href]) => <li><a class="row" href={href}><b>{ask}</b></a></li>)}</ul>
    </div>
  );
}

export function Home() {
  useTitle('');
  const story = useLoad(async () => {
    const item = await record(EXAMPLE);
    return item && { start: [EXAMPLE, item.n] as Ref, ...(await history(item)) };
  }, []);
  const pairs = useLoad(paths, []);
  return (
    <>
      <div class="front">
        <h1 class="big">What in your house has a federal rule?</h1>
        <div class="ask">
          <p class="lead">RefSpec shows how US agencies, laws, regulations and subjects connect, and where each connection comes from.</p>
          <p class="hint">Tap anything in the house, or search.</p>
          <SearchBox label="Name, code or subject" />
          <p class="try">Try {['coffee', 'heart attack', 'MMS', '42 USC 18001', 'コーヒー'].map((q) => <a href={url.search(q)}>{q}</a>)}</p>
          <Scope />
        </div>
        <House />
      </div>
      <Section title="Start with a question"><Questions /></Section>
      <Wait on={story}>
        {(found) => found && (
          <Section title={`What happened to the ${found.start[1]}?`} side="An example answer">
            <Story {...found} />
            <p class="below"><a href={url.record(EXAMPLE)}>Sources include the {found.events[0].records[0][0].split(', ')[0]}</a></p>
          </Section>
        )}
      </Wait>
      <Section title="Browse all" side={`${count(manifest.count)} records from ${manifest.lists.length} lists`}>
        <Collections />
      </Section>
      <Wait on={pairs}>
        {([pair]) => <p class="section">Or play a game on the links between subjects: <a href="/path/">get from {pair[0][1]} to {pair[pair.length - 1][1]}</a>.</p>}
      </Wait>
    </>
  );
}
