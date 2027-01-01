import './style.css';
import { render } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { start } from './data.ts';
import { About } from './about.tsx';
import { Connect } from './connected.tsx';
import { Home } from './home.tsx';
import { IdeaPage } from './idea.tsx';
import { Path } from './path.tsx';
import { Read } from './read.tsx';
import { Ask } from './question.tsx';
import { ListPage, Lists } from './lists.tsx';
import { Record } from './record.tsx';
import { Search } from './search.tsx';
import { classifyRefSpecRoute, isCrossSiteHost, trackAction, trackViewOpen } from './telemetry.ts';
import { SearchBox, useLoad, useTitle, Wait } from './ui.tsx';
import { QUESTIONS } from './words.ts';

const NAV = [
  ['/', 'Home'],
  ['/search/', 'Search'],
  ['/connect/', 'Connect'],
  ['/lists/', 'Browse all'],
  ['/read/', 'Paste text'],
  ['/path/', 'Play'],
];

/** Two lists with one entry matched across them. public/icon.svg holds the same drawing. */
const Mark = () => (
  <svg class="mark" viewBox="0 0 32 32" fill="none" aria-hidden="true">
    <path d="M4 16h5M4 26h5M23 6h5M23 16h5" /><path class="link" d="M4 6h5c9 0 5 20 14 20h5" />
  </svg>
);

function Missing() {
  useTitle('Page not found');
  return (
    <>
      <h1>There is no page here</h1>
      <p>Search for what you need, or <a href="/lists/">browse all</a>.</p>
      <SearchBox label="Name, code or subject" />
    </>
  );
}

function Page({ at, go }: { at: URL; go: (next: URL) => void }) {
  const get = (name: string) => at.searchParams.get(name) ?? '';
  const path = at.pathname.replace(/\/?(index\.html)?$/, '/');
  const question = QUESTIONS.find((q) => q.path === path);
  if (question) return <Ask question={question} q={get('q')} />;
  switch (path) {
    case '/': return <Home />;
    case '/idea/': return <IdeaPage id={get('id')} />;
    case '/read/': return <Read />;
    case '/connect/': return <Connect key={at.search} a={get('a')} b={get('b')} />;
    case '/path/': return <Path key={at.search} from={get('from')} to={get('to')} play={(href) => go(new URL(href, at))} />;
    case '/names/': // An old address of the search page.
    case '/search/': return <Search q={get('q')} only={get('in')} rule={get('rule')} />;
    case '/record/': return <Record id={get('id')} />;
    case '/lists/': return <Lists only={get('in')} />;
    case '/list/': return <ListPage slug={get('id')} page={Math.max(0, (Number(get('page')) || 1) - 1)} />;
    case '/about/': return <About />;
    default: return <Missing />;
  }
}

/** Pages are light until the reader chooses. index.html applies the choice before the page is drawn. */
function Mode() {
  const pick = (mode: string) => {
    document.documentElement.dataset.mode = mode;
    try {
      localStorage.setItem('mode', mode);
    } catch {
      // The choice then lasts until the page closes.
    }
  };
  return (
    <label>Appearance <select value={document.documentElement.dataset.mode ?? 'light'} onChange={(e) => pick(e.currentTarget.value)}>
      <option value="light">Light</option><option value="dark">Dark</option><option value="auto">Match my device</option>
    </select></label>
  );
}

function App() {
  const [at, setAt] = useState(() => new URL(location.href));
  const main = useRef<HTMLElement>(null);
  const moved = useRef(false);
  const lastView = useRef('');
  const ready = useLoad(start, []);

  const go = (next: URL) => {
    history.pushState(null, '', next);
    moved.current = true;
    setAt(next);
    window.scrollTo(0, 0);
  };
  useEffect(() => {
    const click = (event: MouseEvent) => {
      const link = (event.target as Element).closest?.('a');
      if (!link || event.defaultPrevented || event.button) return;
      if (link.origin !== location.origin) {
        if (/^https?:$/.test(link.protocol) && link.hostname) {
          const host = link.hostname.toLowerCase();
          const { route_template } = classifyRefSpecRoute(location.pathname, location.search);
          trackAction({
            surface: route_template === '/' ? 'home' : route_template.split('/')[1] || 'link',
            route_template,
            action_name: isCrossSiteHost(host) ? 'cross_site' : 'outbound_source',
            item_id: host,
          });
        }
        return;
      }
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target || link.hasAttribute('download')) return;
      if (link.hash && link.pathname + link.search === location.pathname + location.search) return;
      event.preventDefault();
      go(new URL(link.href));
    };
    const submit = (event: SubmitEvent) => {
      const form = event.target as HTMLFormElement;
      if (form.method !== 'get' || event.defaultPrevented) return;
      event.preventDefault();
      const next = new URL(form.action);
      for (const [name, value] of new FormData(form)) if (String(value).trim()) next.searchParams.set(name, String(value).trim());
      go(next);
    };
    const back = () => setAt(new URL(location.href));
    const slash = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || (event.target as Element).closest('input, textarea, select')) return;
      event.preventDefault();
      document.querySelector<HTMLInputElement>('input[type=search],input[role=combobox]')?.focus();
    };
    document.addEventListener('click', click);
    document.addEventListener('submit', submit);
    document.addEventListener('keydown', slash);
    window.addEventListener('popstate', back);
    return () => {
      document.removeEventListener('click', click);
      document.removeEventListener('submit', submit);
      document.removeEventListener('keydown', slash);
      window.removeEventListener('popstate', back);
    };
  }, []);
  // After a move, a screen reader starts at the new page rather than at the old link.
  useEffect(() => {
    if (moved.current) main.current?.focus({ preventScroll: true });
    const route = classifyRefSpecRoute(at.pathname, at.search);
    const key = `${route.route_template}\0${route.item_id}`;
    if (key === lastView.current) return;
    const referrer_kind = lastView.current ? 'internal' : undefined;
    lastView.current = key;
    const surface = route.route_template === '/' ? 'home' : route.route_template.split('/')[1] || 'page';
    trackViewOpen({ ...route, surface, referrer_kind });
  }, [at]);

  return (
    <>
      <a class="skip" href="#main">Skip to the page</a>
      <header>
        <div class="in">
          <a class="brand" href="/"><Mark />RefSpec</a>
          <nav aria-label="Site">
            {NAV.map(([href, name]) => (
              <a href={href} aria-current={at.pathname === href ? 'page' : undefined}>{name}</a>
            ))}
          </nav>
        </div>
      </header>
      <main id="main" ref={main} tabIndex={-1} class="in">
        <Wait on={ready}>{() => <Page at={at} go={go} />}</Wait>
      </main>
      <footer>
        <div class="in">
          <p>RefSpec is part of <a href="https://formspec.org">Formspec</a>. It copies public lists and links them. It is not a government site. <a href="/about/">About</a>, <a href="https://github.com/formspec-labs/refspec">Source code</a></p>
          <Mode />
        </div>
      </footer>
    </>
  );
}

render(<App />, document.getElementById('app')!);
