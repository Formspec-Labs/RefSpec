import { useState } from 'preact/hooks';
import { ideaOf, paths, solution, type Near } from './ideas.ts';
import { StepName, Tags } from './idea.tsx';
import { useLoad, useTitle, Wait } from './ui.tsx';
import { many } from './words.ts';

export const Goal = ({ from, to }: { from: string; to: string }) => (
  <p class="goal"><b>{from}</b><svg viewBox="0 0 90 24" role="img" aria-label="to"><path d="M2 12h84M76 3l10 9-10 9" /></svg><b>{to}</b></p>
);

const byName = (a: Near, b: Near) => a[1].localeCompare(b[1]);

function Choices({ at, been, go }: { at: Near; been: Near[]; go: (to: Near) => void }) {
  const idea = useLoad(() => ideaOf(at[0]), [at[0]]);
  return (
    <Wait on={idea}>
      {(here) => {
        const ways: [string, Near[] | undefined][] = [['Go wider', here?.w], ['Go narrower', here?.v], ['Go sideways', here?.s]];
        const visited = new Set(been.map(([key]) => key));
        const groups = ways.map(([name, all]) => ({
          name, left: (all ?? []).filter(([key]) => !visited.has(key)).sort(byName),
        })).filter(({ left }) => left.length);
        if (!groups.length) return <p class="note" role="status">Dead end — step back or try another route.</p>;
        return groups.map(({ name, left }) => (
          <><h3 class="sub">{name}</h3><Tags key={at[0] + name} to={left} label={name.slice(3)} go={go} /></>
        ));
      }}
    </Wait>
  );
}

function Trail({ steps }: { steps: Near[] }) {
  return <ol class="trail">{steps.map((step, i) => <li key={step[0]} aria-current={i === steps.length - 1 ? 'step' : undefined}><StepName to={step} /></li>)}</ol>;
}

function Solution({ best }: { best: Near[] }) {
  const path = useLoad(() => solution(best), [best]);
  return <Wait on={path}>{(steps) => <Trail steps={steps} />}</Wait>;
}

function Game({ best, next }: { best: Near[]; next: () => void }) {
  const [walk, setWalk] = useState([best[0]]);
  const [shown, show] = useState(false);
  const [copied, setCopied] = useState('');
  const here = walk[walk.length - 1];
  const steps = walk.length - 1;
  const least = best.length - 1;
  const won = here[0] === best[least][0];
  const copy = () => {
    const text = walk.map(([, name, via]) => via ? `${name} (via ${via})` : name).join(' > ');
    navigator.clipboard.writeText(text).then(() => setCopied('Copied.'), () => setCopied(text));
  };
  const again = () => {
    setWalk([best[0]]);
    show(false);
    setCopied('');
  };
  return (
    <>
      <Goal from={best[0][1]} to={best[least][1]} />
      {shown ? <Solution best={best} /> : <Trail steps={walk} />}
      <div role="status">
        {won || shown ? (
          <h2>{shown ? `The short way takes ${least} steps.` : steps <= least ? `${steps} steps. Nobody can beat that.` : `You made it in ${steps} steps. The shortest way takes ${least}.`}</h2>
        ) : (
          <p class="quiet">{steps > 0 && `${many(steps, 'step')} so far. `}It can be done in {least}.</p>
        )}
      </div>
      {won || shown ? (
        <p class="pages">
          <button type="button" class="go" onClick={next}>Next pair</button>
          <button type="button" class="more" onClick={again}>Play this one again</button>
          {!shown && <button type="button" class="more" onClick={copy}>Copy my path</button>}
          <span role="status">{copied}</span>
        </p>
      ) : (
        <>
          <Choices at={here} been={walk} go={(to) => setWalk([...walk, to])} />
          <p class="pages">
            {steps > 0 && <button type="button" class="more" onClick={() => setWalk(walk.slice(0, -1))}>Step back</button>}
            <button type="button" class="more" onClick={() => show(true)}>Show me the way</button>
            <button type="button" class="more" onClick={next}>Another pair</button>
          </p>
        </>
      )}
    </>
  );
}

// Kept while the page is open, so that coming back does not start from the first pair.
let turn = 0;

/** A game: get from one idea to another by the links in the lists. */
export function Path() {
  useTitle('Get from here to there');
  const [at, setAt] = useState(turn);
  const all = useLoad(paths, []);
  return (
    <>
      <h1>Get from here to there</h1>
      <p class="lead">Follow links between subjects. A step marked “via” passes through the named subject along the way.</p>
      <Wait on={all}>{(pairs) => <Game best={pairs[at % pairs.length]} next={() => setAt((turn = at + 1))} key={at} />}</Wait>
    </>
  );
}
