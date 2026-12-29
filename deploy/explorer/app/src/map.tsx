import { useEffect, useLayoutEffect, useRef, useState } from 'preact/hooks';
import { common, nearOf, slugOf, ties, type Link, type Near, type Ties } from './connect.ts';
import { listOf, record, type Item } from './data.ts';
import { lined, url } from './ui.tsx';
import { CITING, count, CROSS, KINDS, many, MAP_GROUPS, said, WROTE } from './words.ts';

const ORDER: Link[] = ['use', 'was', 'became', 'handing', 'parent', 'writtenby', 'runby', 'endedby', 'restoredby', 'changedby', 'authority', 'laws', 'before', 'places', 'named', 'namedby', 'moved', 'spans', 'cites', 'citedby', 'ended', 'restored', 'changed', 'writes', 'subjects', 'allows', 'spanned', 'regulations', 'forms', 'children'];
const FIRST = 5;
const MORE = 10;

interface Group { title: string; at: string; shown: Near[]; left: number; by: string }
interface Column { groups: Group[]; again: number }

/** What each record on the path leads to, without the ones already on the map. */
export function columns(path: string[], near: Map<string, Near[]>, all: Ties, wide: Record<string, number>): Column[] {
  const seen = new Set(path);
  const made: Column[] = [];
  path.forEach((from, n) => {
    made[n - 1]?.groups.forEach((group) => group.shown.forEach(({ key }) => seen.add(key)));
    const next = path[n + 1];
    const every = near.get(from) ?? [];
    // The eCFR and the Federal Register both name a rule's writer. One is enough here.
    const links = every.some(({ link, key }) => link === 'writtenby' && slugOf(key) === 'agency') ? every.filter(({ link, key }) => link !== 'writtenby' || slugOf(key) === 'agency') : every;
    const sets = new Map<string, Near[]>();
    for (const one of [...links].sort((a, b) => (ORDER.indexOf(a.link) + 1 || 99) - (ORDER.indexOf(b.link) + 1 || 99))) {
      if (seen.has(one.key) && one.key !== next) continue;
      const title = one.link === 'same' && listOf(from).collection === 'agencies' ? 'The same agency' : one.link === 'writes' && one.ended ? WROTE : MAP_GROUPS[one.link];
      const set = sets.get(title) ?? [];
      if (!set.some(({ key }) => key === one.key)) sets.set(title, [...set, one]);
    }
    const groups = [...sets].map(([title, found]) => {
      // Past the first step, what also ties back to the start comes first. The sort keeps the lists' own order otherwise.
      if (n) found = found.map((one) => [one, common(all, path[0], one.key)] as const).sort((x, y) => y[1] - x[1]).map(([one]) => one);
      const at = `${from} ${title}`;
      const shown = found.slice(0, wide[at] ?? FIRST);
      const picked = found.find(({ key }) => key === next);
      if (picked && !shown.includes(picked)) shown.push(picked);
      const cites = shown.some(({ link }) => link === 'cites' || link === 'citedby');
      const note = cites ? CITING[slugOf(from)]?.replace(/\.$/, '') : undefined;
      const sources = new Set(shown.flatMap(({ sources }) => sources.map(said)));
      const by = [note, ...sources].filter(Boolean).join('. ');
      return { title, at, shown, left: found.length - shown.length, by };
    });
    const again = new Set(links.filter(({ key }) => seen.has(key) && key !== path[n - 1] && key !== next).map(({ key }) => key)).size;
    made.push({ groups, again });
  });
  return made;
}

/** A record and what it leads to, one more column with every tap. */
export function LinkMap({ item, start }: { item: Item; start: string }) {
  const [path, setPath] = useState([start]);
  const [near, setNear] = useState(() => new Map([[start, nearOf(item)]]));
  const [names, setNames] = useState(() => new Map([[start, item.n]]));
  const [all, setAll] = useState<Ties | null>(null);
  const [failed, fail] = useState(false);
  const [wide, setWide] = useState<Record<string, number>>({});
  const [width, setWidth] = useState(0);
  const board = useRef<HTMLDivElement>(null);
  const lines = useRef<SVGSVGElement>(null);
  const moved = useRef(false);

  useEffect(() => {
    ties().then(setAll, () => fail(true));
    const size = () => setWidth(innerWidth);
    addEventListener('resize', size);
    return () => removeEventListener('resize', size);
  }, []);

  const tap = async (key: string, name: string, column: number) => {
    fail(false);
    try {
      if (!near.has(key)) {
        const found = await record(key);
        setNear((old) => new Map(old).set(key, found ? nearOf(found) : []));
      }
      setNames((old) => new Map(old).set(key, name));
      moved.current = true;
      setPath((old) => [...old.slice(0, column), key]);
    } catch {
      fail(true);
    }
  };
  const made = all ? columns(path, near, all, wide) : [];

  // The lines run between boxes that only the browser can place, so they are drawn after each layout.
  useLayoutEffect(() => {
    const flow = lines.current?.parentElement;
    if (!flow || !lines.current) return;
    const draw = () => {
      const base = flow.getBoundingClientRect();
      const boxes = [...flow.querySelectorAll('.col')].map((col) => new Map([...col.querySelectorAll<HTMLElement>('[data-key]')].map((dot) => {
        const r = dot.getBoundingClientRect();
        return [dot.dataset.key!, { l: r.left - base.left, r: r.right - base.left, y: r.top - base.top + r.height / 2 }] as const;
      })));
      const [links, also, chosen]: string[][] = [[], [], []];
      boxes.slice(1).forEach((column, i) => {
        const from = boxes[i].get(path[i]);
        for (const [key, to] of column) {
          const curve = (p: { r: number; y: number }) => `M${p.r} ${p.y}C${(p.r + to.l) / 2} ${p.y} ${(p.r + to.l) / 2} ${to.y} ${to.l} ${to.y}`;
          if (from) (path[i + 1] === key ? chosen : links).push(curve(from));
          if (path[i + 1] === key) for (const { key: other } of near.get(key) ?? []) if (other !== path[i] && boxes[i].has(other)) also.push(curve(boxes[i].get(other)!));
        }
      });
      [links, also, chosen].forEach((set, i) => lines.current?.children[i].setAttribute('d', set.join('')));
    };
    draw();
    document.fonts.ready.then(draw);
    if (moved.current && board.current) {
      moved.current = false;
      const last = flow.lastElementChild as HTMLElement;
      const behavior = matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth';
      board.current.scrollTo({ left: last.offsetLeft + last.offsetWidth + 24 - board.current.clientWidth, behavior });
      if (last.getBoundingClientRect().top < 0) board.current.scrollIntoView({ behavior });
    }
  }, [path, near, wide, all, width]);

  if (failed && !all) return <p class="note stop" role="alert">The map did not load. Check your connection, or use the list.</p>;
  if (!all) return <p class="quiet" role="status">Loading</p>;
  const at = path[path.length - 1];
  const box = (key: string, name: string, column: number, code?: string, viaSam?: boolean) => {
    const shared = column > 1 ? common(all, start, key) : 0;
    const kind = CROSS.some((g) => near.get(path[column - 1])?.some((n) => n.key === key && n.link === g)) ? listOf(key).name : '';
    // One line under the group names every source in it, so a link that nobody states says so itself.
    const ruled = near.get(path[column - 1])?.find((n) => n.key === key && (n.link === 'authority' || n.link === 'allows'))?.sources.every(([how]) => how === 'rule');
    const under = [!kind && code !== name && code, kind, viaSam && 'via SAM.gov', ruled && 'Worked out by a rule', shared > 0 && `${many(shared, 'link')} in common with the start`].filter(Boolean).join('. ');
    return (
      <button type="button" class="dot" data-key={key} key={key} aria-pressed={path[column] === key} onClick={() => tap(key, name, column)}>
        {lined(name, key)}{under && <small>{under}</small>}
      </button>
    );
  };
  return (
    <>
      <p class="quiet">Tap anything to see what it leads to.</p>
      <div class="board" ref={board} tabIndex={0} role="group" aria-label="Map of connections">
        <div class="flow">
          <svg aria-hidden="true" ref={lines}><path class="l" /><path class="x" /><path class="p" /></svg>
          <div class="col"><h3>{KINDS[slugOf(start)] ?? 'You are here'}</h3>{box(start, item.n, 0)}</div>
          {made.map(({ groups, again }, n) => (
            <div class="col" key={`${n} ${path[n]}`}>
              {groups.map(({ title, at: group, shown, left, by }) => (
                <>
                  <h3>{title}</h3>
                  {shown.map((one) => box(one.key, one.name, n + 1, one.code, one.viaSam))}
                  {left > 0 && <button type="button" class="more" onClick={() => setWide({ ...wide, [group]: (wide[group] ?? FIRST) + MORE })}>Show {left > MORE ? `${MORE} more of ${count(left)}` : `${left} more`}</button>}
                  {by && <small class="by">{by}</small>}
                </>
              ))}
              {again > 0 && <p class="quiet">{groups.length ? 'Also linked' : 'Linked only'} to {many(again, 'thing')} already on the map.</p>}
              {!groups.length && !again && <p class="quiet">Nothing more here.</p>}
            </div>
          ))}
        </div>
      </div>
      {failed && <p class="note stop" role="alert">That one did not load. Tap it again.</p>}
      {path.length > 1 && (
        <p class="pages">
          <a href={url.record(at)}>Open {lined(names.get(at) ?? at, at)}</a>
          <a href={url.connect(start, at)}>See how it connects to the start</a>
        </p>
      )}
    </>
  );
}
