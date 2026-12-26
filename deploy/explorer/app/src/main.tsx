import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import './style.css';
import { render } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { start } from './data.ts';
import { About } from './about.tsx';
import { Connections } from './connections.tsx';
import { Home } from './home.tsx';
import { Ids } from './ids.tsx';
import { ListPage, Lists } from './lists.tsx';
import { Record } from './record.tsx';
import { Search } from './search.tsx';
import { SearchBox, useLoad, useTitle, Wait } from './ui.tsx';

const NAV = [
  ['/lists/', 'Lists'],
  ['/connections/', 'Connections'],
  ['/ids/', 'ID numbers'],
  ['/about/', 'About'],
];

function Missing() {
  useTitle('Page not found');
  return (
    <>
      <h1>There is no page here</h1>
      <p>Search for what you need, or <a href="/lists/">look through the lists</a>.</p>
    </>
  );
}

function Page({ at }: { at: URL }) {
  const get = (name: string) => at.searchParams.get(name) ?? '';
  switch (at.pathname.replace(/\/?(index\.html)?$/, '/')) {
    case '/': return <Home />;
    case '/search/': return <Search q={get('q')} only={get('in')} />;
    case '/record/': return <Record id={get('id')} />;
    case '/lists/': return <Lists />;
    case '/list/': return <ListPage slug={get('id')} page={Math.max(0, (Number(get('page')) || 1) - 1)} />;
    case '/connections/': return <Connections only={get('id')} />;
    case '/ids/': return <Ids value={get('q')} />;
    case '/about/': return <About />;
    default: return <Missing />;
  }
}

function App() {
  const [at, setAt] = useState(() => new URL(location.href));
  const main = useRef<HTMLElement>(null);
  const moved = useRef(false);
  const ready = useLoad(start, []);

  useEffect(() => {
    const go = (next: URL) => {
      history.pushState(null, '', next);
      moved.current = true;
      setAt(next);
      window.scrollTo(0, 0);
    };
    const click = (event: MouseEvent) => {
      const link = (event.target as Element).closest?.('a');
      if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      if (link.origin !== location.origin || link.target || link.hasAttribute('download')) return;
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
      document.querySelector<HTMLInputElement>('input[type=search]')?.focus();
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
  }, [at]);

  const home = at.pathname === '/';
  return (
    <>
      <a class="skip" href="#main">Skip to the page</a>
      <header class="top">
        <div class="wide">
          <a class="brand" href="/"><img src="/icon.svg" alt="" width="28" height="28" />RefSpec</a>
          {!home && ready.state === 'ready' && <SearchBox value={at.pathname.startsWith('/search') ? (at.searchParams.get('q') ?? '') : ''} />}
          <nav aria-label="Site">
            {NAV.map(([href, name]) => (
              <a href={href} aria-current={at.pathname === href ? 'page' : undefined}>{name}</a>
            ))}
          </nav>
        </div>
      </header>
      <main id="main" ref={main} tabIndex={-1} class="wide">
        <Wait on={ready}>{() => <Page at={at} />}</Wait>
      </main>
      <footer>
        <div class="wide">
          <p>RefSpec is part of <a href="https://formspec.org">Formspec</a>. It copies public lists and links them. It is not a government site.</p>
          <p><a href="/about/">Where this comes from</a> <a href="https://github.com/formspec-labs/refspec">Source code</a></p>
        </div>
      </footer>
    </>
  );
}

render(<App />, document.getElementById('app')!);
