import { useState } from 'preact/hooks';
import { inList, type Idea } from './ideas.ts';
import { readPassage, type Piece } from './passage.ts';
import { codeOf, Definition, LANGUAGES } from './idea.tsx';
import { trackAction } from './telemetry.ts';
import { lined, url, useLoad, useTitle, Wait } from './ui.tsx';
import { isAppendix } from './text.ts';
import { many } from './words.ts';

const SAMPLE = 'The city council met on Tuesday to talk about drinking water after a hurricane damaged two bridges. Doctors reported more asthma and heart attacks among older adults, and farmers said the floods had killed most of their bees. A school asked for money to remove asbestos and lead before children return. The mayor wants to use solar energy and artificial intelligence to spot leaks, but some residents worry about air pollution and unemployment.';
const VOICES: [slug: string, name: string][] = [
  ['', 'As written'], ['mesh', 'Medical'], ['nasa', 'NASA'], ['eurovoc', 'EU law'], ...LANGUAGES.map(([slug, name]): [string, string] => [slug, name]),
];

function Card({ idea }: { idea: Idea }) {
  const abroad = LANGUAGES.flatMap(([slug, , code]) => inList(idea, slug).slice(0, 1).map((m) => <span lang={code}>{lined(m[2])}</span>));
  return (
    <div class="note">
      <h3 class="sub">{idea.n}</h3>
      <Definition idea={idea} />
      {abroad.length > 0 && <p class="quiet">{abroad.map((name, i) => <>{i > 0 && ', '}{name}</>)}</p>}
      <p><a href={url.idea(idea.k)}>See everything on it{idea.r ? `, with ${many(idea.r, 'federal regulation')}` : ''}</a></p>
    </div>
  );
}

function Reading({ pieces }: { pieces: Piece[] }) {
  const [voice, setVoice] = useState('');
  const [chosen, choose] = useState(-1);
  const found = new Map(pieces.flatMap(({ idea }) => (idea ? [[idea.k, idea]] : [])));
  const ruled = [...found.values()].filter((idea) => idea.r).length;
  const records = new Set(pieces.flatMap(({ key, ambiguous, text }) => key ? [key] : ambiguous ? [text] : []));
  if (!found.size && !records.size) return <p class="note stop">No ideas or references found. Try a longer passage in English.</p>;
  return (
    <>
      <h2>{[found.size && many(found.size, 'idea'), records.size && many(records.size, 'reference')].filter(Boolean).join(' and ')}{ruled > 0 && `, ${ruled} with federal rules`}</h2>
      {found.size > 0 && <>
        <p class="quiet">Pick whose words to read it in, or tap an idea.</p>
        <p class="tags" role="group" aria-label="Whose words">
          {VOICES.map(([slug, name]) => <button type="button" class="tag" aria-pressed={slug === voice} onClick={() => setVoice(slug)}>{name}</button>)}
        </p>
      </>}
      <p class="text">
        {pieces.map(({ text, idea, key, ambiguous }, i) => {
          if (key || ambiguous) return <a href={key ? url.record(key) : url.search(text)}>{text}</a>;
          if (!idea) return text;
          const word = voice ? inList(idea, voice)[0]?.[2] : text;
          return <button type="button" class={word ? '' : 'none'} lang={word && codeOf(voice)} aria-pressed={i === chosen} onClick={() => choose(i)}>{word ? lined(word) : text}</button>;
        })}
      </p>
      {pieces.some(({ key, text }) => key && isAppendix(text)) && <p class="quiet">Appendix citations open the U.S. Code title. This edition has no separate appendix records.</p>}
      {voice && <p class="quiet">Dotted ideas have no word in that list.</p>}
      <div aria-live="polite">{pieces[chosen]?.idea && <Card idea={pieces[chosen].idea} />}</div>
    </>
  );
}

// Kept while the page is open, so that a look at one idea does not lose the text.
let draft = SAMPLE;

/** Finds the ideas in any text, and says them in another list's words. */
export function Read() {
  useTitle('What is this text about?');
  const [text, setText] = useState(draft);
  const pieces = useLoad(async (isCurrent) => {
    const started = performance.now();
    const result = await readPassage(text);
    if (isCurrent()) {
      const ideas = new Set<string>();
      const refs = new Set<string>();
      for (const piece of result.pieces) {
        if (piece.idea) ideas.add(piece.idea.k);
        if (piece.key) refs.add(piece.key);
        else if (piece.ambiguous) refs.add(piece.text);
      }
      trackAction({
        surface: 'read',
        route_template: '/read/',
        action_name: 'read_passage',
        result_count: ideas.size + refs.size,
        latency_ms: Math.round(performance.now() - started),
      });
    }
    return result;
  }, [text]);
  return (
    <>
      <h1>What is this text about?</h1>
      <p class="lead">Paste a passage to find its subjects and agencies, and the laws and regulations it cites by number, such as 42 U.S.C. 7401. Then swap them into medical or Japanese terms.</p>
      <label class="over" for="text">Your text</label>
      <textarea id="text" maxLength={6000} defaultValue={draft} onInput={(e) => (draft = e.currentTarget.value)} />
      <p class="pages"><button type="button" class="go" onClick={() => setText(draft)}>Find the ideas</button></p>
      <p class="quiet below">Your text stays in your browser. The sample is made up. Ideas are found by matching words, so a word with two meanings can come out wrong.</p>
      <Wait on={pieces}>{({ pieces, limited }) => <>
        {limited && <p class="note">Some references or ideas were left unmarked. Try a shorter passage to check them.</p>}
        <Reading pieces={pieces} key={text} />
      </>}</Wait>
    </>
  );
}
