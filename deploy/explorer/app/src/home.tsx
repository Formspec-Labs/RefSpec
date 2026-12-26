import { history, manifest, record, results, type AgencyEvent, type Ref } from './data.ts';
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
          <li class="tie">became, {day(event.date)}</li>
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
  return (
    <>
      <div class="front">
        <h1 class="big">What do you want to know?</h1>
        <div>
          <p class="lead">Look up a US agency, law, regulation, subject or code, and see what it connects to.</p>
          <SearchBox label="Name, code or subject" />
          <p class="try">Try {['MMS', 'Obamacare', 'oil pollution', '42 USC 18001'].map((q) => <a href={url.search(q)}>{q}</a>)}</p>
        </div>
      </div>
      <Section title="Start with a question"><Questions /></Section>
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
