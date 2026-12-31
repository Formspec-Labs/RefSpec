import { useEffect, useRef, useState } from 'preact/hooks';
import { manifest, record, type Extra } from './data.ts';
import { tokens } from './text.ts';
import { Act, Rows, url, useLoad, Wait } from './ui.tsx';
import { capital, count } from './words.ts';

/** `topic` is the Federal Register topic that its regulations are filed under, and `lead` the CFR part to show first.
 * `law` is the law behind the line, where the part cites another one more, and `rule` the section that the line is about. */
interface Thing { name: string; topic: string; lead: string; law?: string; rule: string; says: string; box: [x: number, y: number, width: number, height: number]; art: preact.JSX.Element }

const THINGS: Thing[] = [
  {
    name: 'Christmas tree', topic: '019fc4eb-9000-7ce0-8cdd-0b61ebdc97e1', lead: '7-1214', rule: '7 CFR 1214.52', says: 'Growers of 500 or more Christmas trees a year pay a small fee per tree to promote them.', box: [170, 56, 60, 78],
    art: <><path class="o r" d="M194 120h12v12h-12z" /><path class="o s" d="M200 66l14 18h-7l13 17h-8l14 19h-52l14-19h-8l13-17h-7z" /><circle class="y" cx="200" cy="66" r="4.5" /><circle class="r" cx="194" cy="95" r="3" /><circle class="y" cx="209" cy="108" r="3.5" /><circle class="y" cx="190" cy="112" r="3" /></>,
  },
  {
    name: 'Fireworks', topic: '019fc4eb-9000-7edd-b733-6d18042d9f69', lead: '16-1507', rule: '16 CFR 1507.3', says: 'Most fireworks with a fuse need one that burns for 3 to 9 seconds.', box: [244, 84, 52, 50],
    art: <><path class="o y" d="M256 104h12v24h-12z" /><path class="o r" d="M255 104l7-12 7 12z" /><path class="o w" d="M276 108h10v20h-10z" /><path class="o r" d="M275 108l6-10 6 10z" /><path class="o" d="M262 128v5M281 128v5" /></>,
  },
  {
    name: 'Bunk beds', topic: '019fc4eb-9000-7274-8543-e25414ca191e', lead: '16-1513', rule: '16 CFR 1513.3(a)(1)', says: 'A top bunk needs a guardrail on each side.', box: [38, 158, 116, 140],
    art: <><path class="o y" d="M50 214h92v16H50zM50 272h92v14H50z" /><path class="o w" d="M50 202h92v12H50zM50 260h92v12H50z" /><path class="o r" d="M84 200h58v14H84zM84 258h58v14H84z" /><path class="o w" d="M53 194h26v9H53zM53 252h26v9H53z" /><path class="o" d="M50 176v120M142 176v120M118 188h24M112 230v62M126 230v62M112 246h14M112 262h14M112 278h14" /></>,
  },
  {
    name: 'Jewelry', topic: '019fc4eb-9000-7b16-9445-c5c8bfc8e334', lead: '16-23', rule: '16 CFR 23.3', says: 'Federal guides say when a seller may call jewelry gold.', box: [160, 214, 58, 84],
    art: <><path class="o w" d="M166 250h46v46h-46z" /><path class="o" d="M166 273h46M186 262h6M186 285h6" /><circle class="o" cx="189" cy="238" r="10" stroke-width="3" /><path class="o y" d="M183 226l3-5h6l3 5-6 7z" /></>,
  },
  {
    name: 'Medicine cabinet', topic: '019fc4eb-9000-7257-a969-cfa1d441ed6d', lead: '16-1700', rule: '16 CFR 1700.1(b)(4) and 1700.14(a)(1)', says: 'Most aspirin has to come in a package that is hard for young children to open.', box: [236, 156, 68, 74],
    art: <><path class="o s" d="M242 164h56v60h-56z" /><path class="o" d="M242 195h56" /><path class="o y" d="M250 176h12v19h-12z" /><path class="o w" d="M248 170h16v6h-16zM270 180h9v15h-9zM284 174h9v21h-9zM250 208h20v16h-20z" /><path class="o r" d="M280 210h12v14h-12z" /><path class="o" d="M260 212v8M256 216h8" /></>,
  },
  {
    name: 'Cosmetics', topic: '019fc4eb-9000-7781-bc9e-c36f2f28428f', lead: '21-740', rule: '21 CFR 740.10', says: 'If nobody has shown that a cosmetic is safe, its label has to say so.', box: [308, 196, 58, 54],
    art: <><path class="o k" d="M320 228h14v18h-14z" /><path class="o y" d="M322 220h10v8h-10z" /><path class="o r" d="M323 220v-10l8-6v16z" /><path class="o r" d="M342 230h17v16h-17z" /><path class="o w" d="M346 216h9v14h-9z" /></>,
  },
  {
    name: 'Television', topic: '019fc4eb-9000-75e0-8bd4-3157a620f00f', lead: '47-79', rule: '47 CFR 79.1(b)(1)', says: 'Most new TV programs have to come with captions.', box: [40, 326, 104, 96],
    art: <><path class="o k" d="M48 340h88v56H48z" /><path fill="#ffc83d" d="M54 346h76v44H54z" /><path class="o r" d="M54 390l20-22 14 12 16-20 26 30z" /><path class="o" d="M76 332l16 8 18-12" /><path class="o w" d="M44 398h96v20H44z" /></>,
  },
  {
    name: 'Pets', topic: '019fc4eb-9000-78c4-ad35-56c9c28ff95c', lead: '24-960', rule: '24 CFR 960.707(a)', says: 'People who live in public housing may keep a pet, within reasonable rules.', box: [152, 366, 80, 70],
    art: <><path class="o w" d="M168 430c-4-22 2-34 18-36l14-20 6 8 16 3c4 8-2 13-12 13l-2 32h-8l-2-16-12 1-2 15z" /><path class="o r" d="M194 392l18 6" /><path class="o" d="M168 420c-8-2-10-8-8-14" /><circle class="k" cx="207" cy="385" r="2" /></>,
  },
  {
    name: 'Lead paint', topic: '019fc4eb-9000-783d-8224-ce4769eac44f', lead: '40-745', law: 'law/102-550', rule: '40 CFR 745.100 and 745.107(a)(2)', says: 'Sellers of most homes built before 1978 have to tell buyers about any lead paint they know of.', box: [236, 310, 62, 98],
    art: <><path class="r" d="M246 326h42v32h-42z" /><path class="o y" d="M244 316h46v16h-46z" /><path class="o" d="M290 324h5v22h-28v10" /><path class="o w" d="M263 356h8v24h-8z" /></>,
  },
  {
    name: 'Bicycles', topic: '019fc4eb-9000-7723-aad3-748842488a87', lead: '16-1512', rule: '16 CFR 1512.5(a) and 1512.16', says: 'Most bicycles have to be sold with brakes and reflectors.', box: [288, 368, 84, 72],
    art: <><circle class="o" cx="307" cy="416" r="17" /><circle class="o" cx="352" cy="416" r="17" /><path class="o" stroke-width="3" d="M307 416l14-26h22l9 26M321 390l11 26 11-26M307 416h25M343 390l-3-10h9M317 382h10M321 390l-2-8" /></>,
  },
  {
    name: 'Carpets and rugs', topic: '019fc4eb-9000-76de-bdc3-8e7faa71557e', lead: '16-1630', rule: '16 CFR 1630.4', says: 'Carpets are tested with a small burning tablet to see how far the fire spreads.', box: [44, 436, 140, 32],
    art: <><path class="o r" d="M62 444h104l12 18H50z" /><path class="o y" d="M74 449h80l6 8H68z" /></>,
  },
  {
    name: 'Toys', topic: '019fc4eb-9000-7c8f-b3c8-32a08f57bf02', lead: '16-1500', rule: '16 CFR 1500.18(a)(9)', says: 'Most toys for children under 3 can’t have small parts that they could choke on.', box: [192, 436, 66, 32],
    art: <><path class="o y" d="M198 450h16v16h-16z" /><path class="o r" d="M215 450h16v16h-16z" /><path class="o w" d="M206 440h16v11h-16z" /><circle class="o y" cx="244" cy="458" r="8" /></>,
  },
  {
    name: 'Refrigerator door', topic: '019fc4eb-9000-7fb8-ab82-89a027d3e47a', lead: '16-1750', rule: '16 CFR 1750.4', says: 'A refrigerator door has to open from the inside.', box: [38, 486, 78, 152],
    art: <><path class="o w" d="M46 494h62v140H46z" /><path class="o" d="M46 540h62M98 510v20M98 552v34" /><path class="o y" d="M58 556h18v14H58z" /><path class="o r" d="M66 508h12v14H66z" /></>,
  },
  {
    name: 'Microwave oven', topic: '019fc4eb-9000-7714-a0ae-1b838775b307', lead: '21-1030', rule: '21 CFR 1030.10(c)(2)', says: 'A microwave oven needs at least two safety switches that stop it when the door opens.', box: [122, 516, 80, 50],
    art: <><path class="o w" d="M128 524h68v41h-68z" /><path class="o k" d="M134 530h42v29h-42z" /><path fill="#ffc83d" d="M140 536h30v17h-30z" /><path class="o" d="M184 534h6M184 542h6M184 550h6" /></>,
  },
  {
    name: 'Popcorn', topic: '019fc4eb-9000-7c0d-92e3-cf2d931ddfd1', lead: '7-1215', rule: '7 CFR 1215.51 and 1215.52', says: 'Big popcorn companies pay into a fund that promotes popcorn.', box: [206, 508, 48, 58],
    art: <><path class="o w" d="M212 530h36l-5 35h-26z" /><path class="r" d="M220 531h6l1 33h-5zM234 531h6l-2 33h-5z" /><path class="o y" d="M212 530c-4-8 4-12 8-9 0-8 10-9 12-3 4-5 12-2 10 4 8-1 9 6 6 8z" /></>,
  },
  {
    name: 'Eggs', topic: '019fc4eb-9000-72fe-96f9-0d82cf4a7d0b', lead: '21-118', rule: '21 CFR 118.1 and 118.4(e)', says: 'Big egg farms have to keep eggs at 45°F or colder, starting 36 hours after they are laid.', box: [256, 526, 48, 40],
    art: <><path class="o w" d="M262 552c0-20 12-20 12 0zM275 552c0-20 12-20 12 0zM288 552c0-20 12-20 12 0z" /><path class="o y" d="M259 551h42l-4 14h-34z" /></>,
  },
  {
    name: 'Honey', topic: '019fc4eb-9000-7e03-bd40-45007bdee4cf', lead: '7-1212', rule: '7 CFR 1212.52', says: 'Big honey sellers and importers pay by the pound for honey research and advertising.', box: [308, 484, 56, 38],
    art: <><path class="o y" d="M322 496h26v24h-26z" /><path class="o w" d="M320 488h30v8h-30z" /><path class="o r" d="M322 504h26v8h-26z" /></>,
  },
  {
    name: 'Ice cream', topic: '019fc4eb-9000-7fe7-8cb9-068b2752c67d', lead: '21-135', rule: '21 CFR 135.110(a)(2)', says: 'Plain ice cream has to be at least 10 percent milkfat.', box: [312, 524, 50, 42],
    art: <><path class="o y" d="M322 548h30c0 10-7 14-15 14s-15-4-15-14z" /><path class="o w" d="M322 548c0-9 7-12 10-10 1-9 16-9 16 1 5 0 5 6 4 9z" /><path class="o" d="M331 565h12" /><circle class="r" cx="340" cy="530" r="3.5" /></>,
  },
];

/** What the house says of a CFR part, for the page of that part. */
export const lineOn = (part: string) => THINGS.find(({ lead }) => lead === part);

/** The thing in the house that a question names, as whole words in a row and in either number. Nothing else is guessed. */
export function thingIn(text: string) {
  const words = tokens(text);
  const same = (one: string, other: string) => one === other || `${one}s` === other || one === `${other}s`;
  return THINGS.find(({ name }) => {
    const said = tokens(name);
    return words.some((_, at) => said.every((word, i) => same(word, words[at + i] ?? '')));
  });
}

const FIRST = THINGS.findIndex((t) => t.name === 'Refrigerator door');

export const countOtherLaws = (acts: NonNullable<Extra['acts']>, citedLaws: string[], preferred?: string) => {
  const act = acts.find(([key]) => key === preferred) ?? acts[0];
  // One law can hold several acts, so this counts distinct laws across both extracted acts and directly cited law edges.
  const others = act ? new Set([...acts.map(([key]) => key), ...citedLaws]).size - 1 : 0;
  return { act, others };
};

export function orderHouseParts(
  topicParts: { key: string; label: string; code: string | 0 | null | undefined }[],
  leadKey: string,
  leadRecord: { n: string; c?: string } | null,
) {
  const matchIndex = topicParts.findIndex((part) => part.key === leadKey);
  if (matchIndex >= 0) {
    const parts = [topicParts[matchIndex], ...topicParts.slice(0, matchIndex), ...topicParts.slice(matchIndex + 1)];
    return { parts, inTopic: true, total: topicParts.length };
  }
  const parts = leadRecord ? [{ key: leadKey, label: capital(leadRecord.n), code: leadRecord.c }, ...topicParts] : topicParts;
  return { parts, inTopic: false, total: topicParts.length };
}

async function regulations({ topic, lead, law, says }: Thing) {
  const [item, first] = await Promise.all([record(`fr-topic/${topic}`), record(`cfr/${lead}`)]);
  const writer = (first?.e ?? []).filter(([group]) => group === 'writtenby').flatMap(([, , all]) => all).find(([list]) => manifest.lists[list].slug === 'agency')?.[2];
  const acts = first?.x?.acts ?? [];
  const cited = (first?.e ?? []).filter(([group]) => group === 'authority').flatMap(([, , all]) => all).filter(([list]) => manifest.lists[list].slug === 'law').map(([, key]) => `law/${key}`);
  const { act, others } = countOtherLaws(acts, cited, law);
  const topicParts = (item?.e ?? []).filter(([group]) => group === 'regulations').flatMap(([, , all]) => all).map(([list, key, label, code]) => ({ key: `${manifest.lists[list].slug}/${key}`, label: capital(label), code }));
  const rule = `cfr/${lead}`;
  const { parts, inTopic, total } = orderHouseParts(topicParts, rule, first ?? null);
  return { says, writer, act, others, rule, topic: item?.n ?? '', parts, inTopic, total };
}

// Preact sets this one as written, and SVG knows only the lowercase name.
const Drawn = ({ thing: { name, box: [x, y, width, height], art }, picked, found, pick }: { thing: Thing; picked: boolean; found: boolean; pick: () => void }) => (
  <g role="button" tabindex={0} aria-label={name} aria-pressed={picked} onClick={pick}
    onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } }}>
    <rect class="hit" x={x} y={y} width={width} height={height} rx="6" />
    {art}
    {found && <><circle class="y got" cx={x + width - 9} cy={y + 9} r="9" /><path class="got" d={`M${x + width - 13} ${y + 9}l3 3.5 5-6.5`} /></>}
  </g>
);

// Kept while the page is open, so that coming back does not start the hunt again.
const found = new Set([FIRST]);

/** A house to tap through. Every object leads to the federal regulations filed under it. */
export function House() {
  const [at, setAt] = useState(FIRST);
  const rules = useLoad(() => regulations(THINGS[at]), [at]);
  const tell = useRef<HTMLDivElement>(null);
  const picked = useRef(false);
  // On a phone the answer is below the house, so a tap has to bring it into view.
  useEffect(() => {
    if (!picked.current || rules.state === 'wait') return;
    picked.current = false;
    tell.current?.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  }, [rules]);
  const all = found.size === THINGS.length;
  const total = useLoad(async () => all && new Set((await Promise.all(THINGS.map(regulations))).flatMap((r) => r.parts.map((p) => p.key))).size, [all]);
  const pick = (n: number) => {
    found.add(n);
    picked.current = true;
    setAt(n);
  };
  return (
    <>
      <div class="rooms">
        <p class="hint">Tap anything in the house.</p>
        <svg class="house" viewBox="0 0 400 652" role="group" aria-label="A house cut open to show its rooms">
          <path class="o s" d="M296 100V22h30v78" /><path class="o w" d="M28 132V640H372V132" /><path class="o y" d="M6 138 200 14 394 138H362L200 36 38 138Z" /><path class="o w" d="M44 134 200 38 356 134Z" />
          <path class="s" d="M29 142H371V300H29Z" /><path class="w" d="M224 142H371V300H224Z" /><path class="s" d="M29 470H371V640H29Z" />
          <path class="o" d="M28 138H372M28 300H372M28 470H372M224 138V300M20 640H380" stroke-width="3" />
          <path class="o w" d="M242 248h122v8c0 14-10 20-24 20h-74c-14 0-24-6-24-20z" /><path class="o" d="M290 276v22M316 276v22M284 248v-10h14" />
          <path class="o w" d="M124 576h240v60H124z" /><path class="o y" d="M120 566h248v10H120z" /><path class="o" d="M184 576v60M244 576v60M304 576v60M172 600v10M232 600v10M256 600v10M316 600v10" />
          <path class="o" d="M304 522h64" stroke-width="3" />
          {THINGS.map((t, n) => <Drawn thing={t} picked={n === at} found={found.has(n)} pick={() => pick(n)} />)}
        </svg>
      </div>
      <div class="tell" ref={tell} aria-live="polite">
        <Wait on={rules}>
          {({ says, writer, act, others, rule, topic, parts, inTopic, total }) => (
            <>
              <h2>{says}</h2>
              <p class="quiet">Code of Federal Regulations (CFR)</p>
              <Rows rows={parts.slice(0, 1)} />
              <p>{writer && `Written by the ${writer}`}{act ? <> {writer ? 'under' : 'It cites'} <Act act={act} />{others > 0 && (others === 1 ? ' and another law' : ' and other laws')}.</> : <>{writer && '. '}<a href={url.record(rule)}>See the law behind it</a></>}</p>
              <p class="quiet">{inTopic ? (total > 1 ? `This is one of ${count(total)} regulations` : 'This is the only regulation') : `${count(total)} other ${total === 1 ? 'regulation is' : 'regulations are'}`} filed under “{topic}”.</p>
              <Rows rows={parts.slice(1)} start={0} key={topic} />
              <p class="below"><a href={`${url.search(topic)}&rule=${rule.slice(4)}`}>Look up “{topic}”</a></p>
            </>
          )}
        </Wait>
        <p class="quiet below">
          {all ? `You found all ${THINGS.length}.` : `${found.size === 1 ? 'This is' : 'You have found'} ${found.size} of ${THINGS.length}. Tap another.`}
          {total.state === 'ready' && total.value && ` Together they lead to ${count(total.value)} regulations.`}
          {all && <> Now <a href="/rules/">look up something of your own</a>.</>}
        </p>
      </div>
    </>
  );
}
