import { manifest } from './data.ts';
import { Section, url, useTitle } from './ui.tsx';
import { about, COLLECTIONS, day, RIGHTS } from './words.ts';

export function About() {
  useTitle('About');
  return (
    <>
      <h1>About RefSpec</h1>
      <p class="lead">RefSpec copies the lists of names, codes and subjects that the US government uses, keeps each one as its publisher wrote it, and links them to each other.</p>
      <p>This site holds {about(manifest.count)} records and {about(manifest.links)} links between them. It is a copy and can fall behind. For legal or official use, follow the link to the source on each record. RefSpec is not a government agency.</p>
      <Section title="How to read a link">
        <ul class="rows">
          <li class="flat"><b>A publisher says so</b><small>The list’s own publisher states the link. The page names it.</small></li>
          <li class="flat"><b>Decided by RefSpec</b><small>Neither publisher states it. RefSpec compared the records and wrote down why they match. RefSpec’s owner approved the matches in its list of agencies. AI reviewers settled the others.</small></li>
          <li class="flat"><b>Matched by one RefSpec AI reader</b><small>One AI reader chose, by name, the Federal Register agency behind the agency code on a government form. Nobody checked each one.</small></li>
          <li class="flat"><b>Matched by RefSpec AI reviewers who worked apart</b><small>For example, two AI reviewers compared eCFR agencies with Federal Register agencies without seeing each other’s answers.</small></li>
          <li class="flat"><b>Matched by independent AI reviewers from different providers</b><small>RefSpec checked Federal Register topics, Library of Congress headings, and links from congressional, audit and lobbying lists using models from different providers. The reviewers worked independently and RefSpec kept the agreements. Use these links to find related records.</small></li>
          <li class="flat"><b>Worked out by a rule</b><small>A fixed rule made the link, such as a code that starts with another code. The page gives the rule. Links between lists that rest only on a rule stay closed until you open them.</small></li>
        </ul>
      </Section>
      <Section title="How ideas are made">
        <p>An idea, such as <a href={url.search('coffee')}>coffee</a>, gathers the records that name one thing. It starts from a Library of Congress heading, or from a Federal Register topic that has none, and takes the records that publishers or RefSpec reviewers match to it. For some lists, RefSpec also looks for records that use the same words. The same word can mean another thing, so each page marks those records and takes no definition or link from them. Each idea says how every record was matched. There are {about(manifest.ideas.count)} of them.</p>
      </Section>
      {COLLECTIONS.map(([id, name]) => (
        <Section title={name}>
          <ul class="rows">
            {manifest.lists.filter((l) => l.collection === id).map((l) => (
              <li><a class="row" href={url.list(l.slug)}><b>{l.name}</b><small>{[l.publisher, l.date && `dated ${day(l.date)}`, RIGHTS[l.rights][0]].filter(Boolean).join(', ')}</small></a></li>
            ))}
          </ul>
        </Section>
      ))}
    </>
  );
}
