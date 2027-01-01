import { useEffect, useState } from 'preact/hooks';
import { manifest } from './data.ts';
import { goalDistances, ideaGraph, ideaIndexOf, ideaNamed, ideaOf, ideaSuggest, listOfMember, memberKey, paths, solution, solveIdeaPath, type Near } from './ideas.ts';
import { LANGUAGES, StepName, Tags } from './idea.tsx';
import { trackAction } from './telemetry.ts';
import { lined, url, useLoad, useTitle, Wait } from './ui.tsx';
import { many, NEAR, NEAR_EXAMPLE } from './words.ts';

const Goal = ({ from, to }: { from: string; to: string }) => (
  <p class="goal"><b>{from}</b><svg viewBox="0 0 90 24" role="img" aria-label="to"><path d="M2 12h84M76 3l10 9-10 9" /></svg><b>{to}</b></p>
);

type Play = (href: string) => void;

function SubjectPicker({ label, value, pick }: { label: string; value: Near; pick: (value: Near) => void }) {
  const [key, text] = value;
  const [open, setOpen] = useState(false);
  const [matches, setMatches] = useState<Near[]>([]);
  const [active, setActive] = useState(-1);
  const id = 'suggest-' + label;
  useEffect(() => {
    setMatches([]);
    setActive(-1);
    if (!open || key || text.trim().length < 2) return;
    let current = true;
    const timer = setTimeout(() => {
      ideaSuggest(text).then((rows) => { if (current) setMatches(rows); }, () => {});
    }, 150);
    return () => { current = false; clearTimeout(timer); };
  }, [open, key, text]);
  const shown = open && matches.length > 0;
  const choose = (row: Near) => { pick(row); setOpen(false); };
  return (
    <div class="subject">
      <label for={label}>{label}</label>
      <input id={label} type="text" role="combobox" aria-autocomplete="list" aria-controls={id}
        aria-expanded={shown} aria-activedescendant={shown && active >= 0 ? id + active : undefined}
        required autocomplete="off" placeholder="Find a subject" value={text}
        onInput={(e) => { pick(['', e.currentTarget.value]); setOpen(true); }}
        onFocus={(e) => { e.currentTarget.select(); setOpen(true); }} onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') { e.preventDefault(); setOpen(false); }
          if (!shown) return;
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            setActive(e.key === 'ArrowDown' ? (active + 1) % matches.length : (active <= 0 ? matches.length : active) - 1);
          }
          if (e.key === 'Enter' && active >= 0) { e.preventDefault(); choose(matches[active]); }
        }} />
      <ul id={id} role="listbox" aria-label={label} hidden={!shown}>
        {matches.map((row, i) => (
          <li id={id + i} key={row[0]} role="option" aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()} onClick={() => choose(row)}>
            {row[1]}{matches.some(([k, n]) => n === row[1] && k !== row[0]) && <small> ({row[0]})</small>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function FreePlay({ start, end, play, playing }: { start: Near; end: Near; play: Play; playing?: boolean }) {
  const [from, setFrom] = useState(start);
  const [to, setTo] = useState(end);
  const [note, setNote] = useState('');
  const resolve = async ([key, text]: Near) => key || (await ideaNamed(text))?.k;
  const random = async (button: HTMLButtonElement) => {
    const graph = await ideaGraph();
    if (!button.isConnected) return;
    if (graph?.numNodes) {
      // Some subjects have no links. Bound the retries even for a sparse snapshot.
      for (let i = 0; i < 12; i++) {
        const pair = graph.suggestReachablePair(Math.floor(Math.random() * graph.numNodes));
        if (pair) return play(url.path(graph.keys[pair[0]], graph.keys[pair[1]]));
      }
    }
    setNote('Try one of the example pairs.');
  };
  const failed = () => setNote('The subjects did not load. Try again.');
  return (
    <details class="free" open={!playing}>
      <summary>Play any two subjects</summary>
      <form onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        Promise.all([resolve(from), resolve(to)]).then(([a, b]) => {
          if (!form.isConnected) return;
          if (!a || !b) setNote('Choose a subject from each list.');
          else if (a === b) setNote('Choose two different subjects.');
          else play(url.path(a, b));
        }).catch(failed);
      }}>
        <SubjectPicker label="From" value={from} pick={(row) => { setFrom(row); setNote(''); }} />
        <SubjectPicker label="To" value={to} pick={(row) => { setTo(row); setNote(''); }} />
        <button type="submit">Play</button>
      </form>
      {note && <p role="status" class="note below">{note}</p>}
      <div class="try">
        <a href={url.path('lcsh/sh85018593', 'lcsh/sh85024603')}>Cacao → Chocolate</a>
        <a href={url.path('lcsh/sh85113862', 'lcsh/sh85012832')}>Rice → Beer</a>
        <button type="button" class="more" onClick={(e) => random(e.currentTarget).catch(failed)}>Random pair</button>
      </div>
    </details>
  );
}

function Hint({ walk, goal }: { walk: Near[]; goal: Near }) {
  const at = walk.at(-1)![0];
  const hint = useLoad(async () => {
    const [graph, hops, index] = await Promise.all([ideaGraph(), goalDistances(goal[0]), ideaIndexOf(at)]);
    if (!graph || !hops || index === undefined || hops[index] < 0) return 'Step back and try another route.';
    const left = hops[index];
    const visited = new Set(walk.map(([key]) => key));
    const closer = graph.neighborsOf(index).find((step) => hops[step.index] === left - 1 && !visited.has(step.key));
    const direction = closer && { w: 'wider', v: 'narrower', s: 'sideways' }[closer.kind];
    return `${many(left, 'step')} from ${goal[1]} — ${direction ? 'try going ' + direction : 'step back to get closer'}.`;
  }, [walk, goal]);
  return <div role="status" class="note"><Wait on={hint}>{(text) => text}</Wait></div>;
}

const byName = (a: Near, b: Near) => a[1].localeCompare(b[1]);

function Choices({ at, been, go, custom }: { at: Near; been: Near[]; go: (to: Near) => void; custom?: boolean }) {
  const idea = useLoad(async () => {
    // A saved game needs only its current Idea. Free play already has every link in memory.
    const graph = custom && await ideaGraph();
    if (!graph) return ideaOf(at[0]);
    const index = await ideaIndexOf(at[0]);
    if (index === undefined) return null;
    const groups: Record<'w' | 'v' | 's', Near[]> = { w: [], v: [], s: [] };
    for (const { kind, key, name, via } of graph.neighborsOf(index)) {
      groups[kind].push(via ? [key, name, via] : [key, name]);
    }
    return groups;
  }, [at[0], custom]);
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

/** Why two subjects that sound alike can stand far apart, with the near matches of the subject the player is on.
 * Free play holds every link in memory, so the subject's records load only when the reader opens this. */
function NearMatches({ at }: { at: Near }) {
  const [open, setOpen] = useState(false);
  const found = useLoad(async () => (open ? ideaOf(at[0]) : null), [open, at[0]]);
  return (
    <details class="below" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>How near matches affect paths</summary>
      <p>{NEAR}</p>
      <p>{NEAR_EXAMPLE}</p>
      {open && (
        <Wait on={found}>
          {(idea) => {
            if (!idea) return null;
            const near = idea.m.filter((m) => m[3] === 'close');
            if (!near.length) return <p class="quiet">No near match is grouped with {at[1]}.</p>;
            return (
              <>
                <h3 class="sub">Near matches grouped with {at[1]}</h3>
                <ul class="wrapped">
                  {near.map((m) => {
                    const { slug, name } = listOfMember(m);
                    const [, language, code] = LANGUAGES.find(([s]) => s === slug) ?? [];
                    return <li><a href={url.record(memberKey(m))} lang={code}>{lined(m[2])}</a> <small>{language ?? name}</small></li>;
                  })}
                </ul>
              </>
            );
          }}
        </Wait>
      )}
    </details>
  );
}

function Trail({ steps }: { steps: Near[] }) {
  return <ol class="trail">{steps.map((step, i) => <li key={step[0]} aria-current={i === steps.length - 1 ? 'step' : undefined}><StepName to={step} /></li>)}</ol>;
}

function Solution({ best }: { best: Near[] }) {
  const path = useLoad(() => solution(best), [best]);
  return <Wait on={path}>{(steps) => <Trail steps={steps} />}</Wait>;
}

function Game({ best, next, custom }: { best: Near[]; next: () => void; custom?: boolean }) {
  const [walk, setWalk] = useState([best[0]]);
  const [shown, show] = useState(false);
  const [hinted, hint] = useState(false);
  const [copied, setCopied] = useState('');
  const here = walk[walk.length - 1];
  const steps = walk.length - 1;
  const least = best.length - 1;
  const won = here[0] === best[least][0];
  useEffect(() => {
    if (!won) return;
    trackAction({
      surface: 'path',
      route_template: '/path/',
      action_name: 'path_win',
      item_id: custom ? 'custom' : 'saved',
      result_count: steps,
      status: steps <= least ? 'optimal' : 'ok',
    });
  }, [won]);
  const copy = () => {
    const text = walk.map(([, name, via]) => via ? `${name} (via ${via})` : name).join(' > ');
    trackAction({
      surface: 'path',
      route_template: '/path/',
      action_name: 'copy_citation',
      item_id: 'path_trail',
      result_count: steps,
    });
    navigator.clipboard.writeText(text).then(() => setCopied('Copied.'), () => setCopied(text));
  };
  const again = () => {
    setWalk([best[0]]);
    show(false);
    hint(false);
    setCopied('');
  };
  return (
    <>
      <Goal from={best[0][1]} to={best[least][1]} />
      {shown && !custom ? <Solution best={best} /> : <Trail steps={shown ? best : walk} />}
      <div role="status">
        {won || shown ? (
          <h2>{shown ? `The short way takes ${many(least, 'step')}.` : steps <= least ? `${many(steps, 'step')}. Nobody can beat that.` : `You made it in ${many(steps, 'step')}. The shortest way takes ${least}.`}</h2>
        ) : (
          <p class="quiet">{steps > 0 && `${many(steps, 'step')} so far. `}Shortest: {many(least, 'step')}.</p>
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
          <p class="pages moves">
            {manifest.ideas.graph && <button type="button" class="more" aria-expanded={hinted} onClick={() => hint(!hinted)}>{hinted ? 'Hide hint' : 'Hint'}</button>}
            {steps > 0 && <button type="button" class="more" onClick={() => setWalk(walk.slice(0, -1))}>Step back</button>}
            <button type="button" class="more" onClick={() => show(true)}>Show me the way</button>
            <button type="button" class="more" onClick={next}>Another pair</button>
          </p>
          {hinted && <Hint key={here[0]} walk={walk} goal={best[least]} />}
          <Choices key={here[0]} custom={custom} at={here} been={walk} go={(to) => setWalk([...walk, to])} />
        </>
      )}
      <NearMatches at={here} />
    </>
  );
}

// Kept while the page is open, so that coming back does not start from the first pair.
let turn = 0;

function SavedGame() {
  const [at, setAt] = useState(turn);
  const all = useLoad(paths, []);
  return <Wait on={all}>{(pairs) => pairs.length > 0 && <Game best={pairs[at % pairs.length]} next={() => setAt((turn = at + 1))} key={at} />}</Wait>;
}

function CustomGame({ from, to, play }: { from: string; to: string; play: Play }) {
  const pair = useLoad(async () => {
    const best = from && to && from !== to ? await solveIdeaPath(from, to) : null;
    if (best) return { start: best[0], end: best.at(-1)!, best };
    const subject = async (key: string): Promise<Near> => {
      const idea = key && await ideaOf(key);
      return idea ? [idea.k, idea.n] : ['', ''];
    };
    const [start, end] = await Promise.all([subject(from), subject(to)]);
    let note = 'No link path connects these two subjects in the lists yet.';
    if ((from && !start[0]) || (to && !end[0])) note = 'One of these subjects is missing. Choose another.';
    else if (from === to) note = 'Choose two different subjects.';
    else if (!from || !to) note = from ? 'Choose a destination to play.' : 'Choose a starting subject to play.';
    return { start, end, note };
  }, [from, to]);
  return (
    <Wait on={pair}>{({ start, end, best, note }) => (
      <>
        <FreePlay start={start} end={end} play={play} playing={!!best} />
        {best ? <Game best={best} custom next={() => play(url.path())} /> : <p class="note" role="status">{note}</p>}
      </>
    )}</Wait>
  );
}

/** A game: get from one idea to another by the links in the lists. */
export function Path({ from, to, play }: { from: string; to: string; play: Play }) {
  useTitle('Get from here to there');
  const custom = from || to;
  return (
    <>
      <h1>Get from here to there</h1>
      <p class="lead">Tap from subject to subject until you reach the last one. A step marked “via” passes through the named subject along the way.</p>
      {custom && manifest.ideas.graph ? <CustomGame from={from} to={to} play={play} /> : (
        <>
          {manifest.ideas.graph && <FreePlay start={['', '']} end={['', '']} play={play} />}
          {custom && <p class="note">This edition only has the saved pairs.</p>}
          <SavedGame />
        </>
      )}
    </>
  );
}
