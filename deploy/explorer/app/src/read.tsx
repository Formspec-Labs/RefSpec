import { useState } from 'preact/hooks';
import { englishNames, ideaAt, inList, split, type Idea } from './ideas.ts';
import { codeOf, LANGUAGES } from './idea.tsx';
import { lined, url, useLoad, useTitle, Wait } from './ui.tsx';
import { capital, many } from './words.ts';

const SAMPLE = 'The city council met on Tuesday to talk about drinking water after a hurricane damaged two bridges. Doctors reported more asthma and heart attacks among older adults, and farmers said the floods had killed most of their bees. A school asked for money to remove asbestos and lead before children return. The mayor wants to use solar energy and artificial intelligence to spot leaks, but some residents worry about air pollution and unemployment.';
const VOICES: [slug: string, name: string][] = [
  ['', 'As written'], ['mesh', 'Medical'], ['nasa', 'NASA'], ['eurovoc', 'EU law'], ...LANGUAGES.map(([slug, name]): [string, string] => [slug, name]),
];

interface Piece { text: string; idea?: Idea }

async function read(text: string): Promise<Piece[]> {
  const names = await englishNames();
  return Promise.all(split(text, names).map(async (run) => ({ text: run.text, idea: run.idea === undefined ? undefined : await ideaAt(run.idea) })));
}

function Card({ idea }: { idea: Idea }) {
  const abroad = LANGUAGES.flatMap(([slug, , code]) => inList(idea, slug).slice(0, 1).map((m) => <span lang={code}>{lined(m[2])}</span>));
  return (
    <div class="note">
      <h3 class="sub">{idea.n}</h3>
      {idea.d && <p>{capital(idea.d[0])}</p>}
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
  if (!found.size) return <p class="note stop">No ideas found. Try a longer passage in English.</p>;
  return (
    <>
      <h2>{many(found.size, 'idea')} in it{ruled > 0 && `, ${ruled} with federal rules`}</h2>
      <p class="quiet">Pick whose words to read it in, or tap an idea.</p>
      <p class="tags" role="group" aria-label="Whose words">
        {VOICES.map(([slug, name]) => <button type="button" class="tag" aria-pressed={slug === voice} onClick={() => setVoice(slug)}>{name}</button>)}
      </p>
      <p class="text">
        {pieces.map(({ text, idea }, i) => {
          if (!idea) return text;
          const word = voice ? inList(idea, voice)[0]?.[2] : text;
          return <button type="button" class={word ? '' : 'none'} lang={word && codeOf(voice)} aria-pressed={i === chosen} onClick={() => choose(i)}>{word ? lined(word) : text}</button>;
        })}
      </p>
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
  const pieces = useLoad(() => read(text), [text]);
  return (
    <>
      <h1>What is this text about?</h1>
      <p class="lead">Paste anything to see the ideas in it. Then read it in a doctor’s words, or in Japanese.</p>
      <label class="over" for="text">Your text</label>
      <textarea id="text" maxLength={6000} defaultValue={draft} onInput={(e) => (draft = e.currentTarget.value)} />
      <p class="pages"><button type="button" class="go" onClick={() => setText(draft)}>Find the ideas</button></p>
      <p class="quiet below">Your text stays in your browser. The sample is made up. Ideas are found by matching words, so a word with two meanings can come out wrong.</p>
      <Wait on={pieces}>{(found) => <Reading pieces={found} key={text} />}</Wait>
    </>
  );
}
