import { useState } from 'preact/hooks';
import { ideaOf, paths, type Near } from './ideas.ts';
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
        return ways.map(([name, all]) => {
          const left = (all ?? []).filter(([key]) => !been.some(([k]) => k === key)).sort(byName);
          return left.length > 0 && <><h3 class="sub">{name}</h3><p class="tags">{left.map((to) => <button type="button" class="tag" onClick={() => go(to)}>{to[1]}</button>)}</p></>;
        });
      }}
    </Wait>
  );
}

function Game({ best, next }: { best: Near[]; next: () => void }) {
  const [walk, setWalk] = useState([best[0]]);
  const [shown, show] = useState(false);
  const [copied, setCopied] = useState('');
  const here = walk[walk.length - 1];
  const steps = walk.length - 1;
  const least = best.length - 1;
  const won = here[0] === best[least][0];
  const trail = shown ? best : walk;
  const copy = () => {
    const text = walk.map(([, name]) => name).join(' > ');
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
      <ol class="trail">{trail.map(([key, name], i) => <li key={key} aria-current={i === trail.length - 1 ? 'step' : undefined}>{name}</li>)}</ol>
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
      <p class="lead">Each tap follows a real link in an official subject list.</p>
      <Wait on={all}>{(pairs) => <Game best={pairs[at % pairs.length]} next={() => setAt((turn = at + 1))} key={at} />}</Wait>
    </>
  );
}
