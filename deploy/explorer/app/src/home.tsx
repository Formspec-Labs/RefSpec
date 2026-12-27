import { history, manifest, record, results, type AgencyEvent, type Ref } from './data.ts';
import { House } from './house.tsx';
import { paths } from './ideas.ts';
import { Goal } from './path.tsx';
import { Collections, Questions, SearchBox, Section, url, useLoad, useTitle, Wait } from './ui.tsx';
import { count, day } from './words.ts';

const EXAMPLE = 'agency/minerals-management-service';

const Names = ({ refs }: { refs: Ref[] }) => <>{refs.map(([key, name]) => <a href={url.record(key)}>{name}</a>)}</>;

function Story({ events, start }: { events: AgencyEvent[]; start: Ref }) {
  return (
    <ul class="strand">
      <li class="node here"><small>It was</small><Names refs={[start]} /></li>
      {events.map((event) => (
        <>
          <li class="tie">{event.open ? 'began to hand over to' : 'became'}, {day(event.date)}</li>
          <li class="node"><Names refs={results(event)} /></li>
        </>
      ))}
    </ul>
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
          <p class="lead">Tap anything. Or look up a US agency, law, regulation, code or any idea, and see what it connects to.</p>
          <SearchBox label="Name, code or subject" />
          <p class="try">Try {['coffee', 'heart attack', 'MMS', '42 USC 18001', 'コーヒー'].map((q) => <a href={url.search(q)}>{q}</a>)}</p>
        </div>
        <House />
      </div>
      <Section title="Start with a question"><Questions /></Section>
      <Wait on={pairs}>
        {([pair]) => (
          <Section title="Can you get from here to there?" side="A game played on the links between subjects">
            <Goal from={pair[0][1]} to={pair[pair.length - 1][1]} />
            <p class="below"><a href="/path/">Play it</a></p>
          </Section>
        )}
      </Wait>
      <Wait on={story}>
        {(found) => found && (
          <Section title={`What happened to the ${found.start[1]}?`} side="An example answer">
            <Story {...found} />
            <p class="below"><a href={url.record(EXAMPLE)}>See the dates and sources</a></p>
          </Section>
        )}
      </Wait>
      <Section title="Or look through everything" side={`${count(manifest.count)} records from ${manifest.lists.length} lists`}>
        <Collections />
      </Section>
    </>
  );
}
