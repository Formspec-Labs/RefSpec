import type { Link } from './connect.ts';
import type { Group, Source } from './data.ts';

export interface Question { path: string; icon: string; ask: string; hint: string; box: string; go?: string; lists: string[]; none: string; try: [key: string, label: string][] }
export const QUESTIONS: Question[] = [
  { path: '/rules/', icon: 'regulations', ask: 'Which regulations cover a subject?', hint: 'Such as oil pollution, food labeling or student aid', box: 'Subject, such as oil pollution', lists: ['fr-topic'], none: 'The Federal Register has no subject with that name.',
    try: [['fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327', 'Oil pollution'], ['fr-topic/019fc4eb-9000-7ba4-befc-672a360c3815', 'Water supply'], ['fr-topic/019fc4eb-9000-7a64-bca1-d6de76bfc007', 'Food labeling'], ['fr-topic/019fc4eb-9000-7396-93ca-4c9595ee7c43', 'Student aid']] },
  { path: '/writes/', icon: 'regulations', ask: 'Which regulations does an agency write?', hint: 'Pick an agency and get its rules and the laws behind them', box: 'Agency name or initials', lists: ['agency', 'ecfr-agency'], none: 'No agency has that name.',
    try: [['agency/environmental-protection-agency', 'Environmental Protection Agency'], ['agency/food-and-drug-administration', 'Food and Drug Administration'], ['agency/federal-aviation-administration', 'Federal Aviation Administration'], ['agency/national-park-service', 'National Park Service']] },
  { path: '/agency/', icon: 'agencies', ask: 'What happened to an agency?', hint: 'See renames, splits and mergers, with dates', box: 'Agency name or initials', lists: ['agency', 'court'], none: 'RefSpec has no agency or court by that name.',
    try: [['agency/minerals-management-service', 'Minerals Management Service'], ['agency/immigration-and-naturalization-service', 'Immigration and Naturalization Service'], ['agency/thrift-supervision-office', 'Thrift Supervision Office'], ['agency/customs-service', 'Customs Service']] },
  { path: '/why/', icon: 'laws', ask: 'What law allows this regulation?', hint: 'See the laws that each regulation cites', box: 'Name or number, such as 40 CFR 112', lists: ['cfr'], none: 'No regulation here has that name or number.',
    try: [['cfr/40-112', '40 CFR 112, oil pollution prevention'], ['cfr/21-101', '21 CFR 101, food labeling'], ['cfr/29-1910', '29 CFR 1910, workplace safety'], ['cfr/14-107', '14 CFR 107, small drones']] },
  { path: '/code/', icon: 'ids', ask: 'What is this code or number?', hint: 'Such as 01001 or 0970-AD30', box: 'Paste a code or number', go: 'Check', lists: [], none: 'No record or ID format here fits that.', try: [] },
  { path: '/law/', icon: 'laws', ask: 'Where did a law end up in the U.S. Code?', hint: 'The U.S. Code holds federal laws, sorted by subject. Try Obamacare', box: 'Popular name or public law number', lists: ['law'], none: 'No law here has that name.',
    try: [['law/111-148', 'Patient Protection and Affordable Care Act'], ['law/116-136', 'CARES Act'], ['law/107-56', 'USA PATRIOT Act'], ['law/104-191', 'HIPAA']] },
];
/** Questions that the front page answers in one tap, one for each kind of record it counts. Nobody has to know what to
 * type first. connect.test.ts opens each one, so a question whose answer has gone fails there. */
export const ENTRIES: [ask: string, href: string][] = [
  ['How are the EPA and the Clean Air Act connected?', '/connect/?a=agency/environmental-protection-agency&b=law/1955-ch360'],
  ['What happened to the Immigration and Naturalization Service?', '/record/?id=agency/immigration-and-naturalization-service'],
  ['Which regulations cover food labeling?', '/rules/?q=food+labeling'],
  ['What law backs 40 CFR 112?', '/record/?id=cfr/40-112'],
];
export const COLLECTIONS: [id: string, name: string, about: string][] = [
  ['agencies', 'Agencies and courts', 'Names, histories and codes'],
  ['laws', 'Laws and the U.S. Code', 'Popular names, executive orders and every section'],
  ['regulations', 'Regulations', 'The Code of Federal Regulations (CFR), the laws behind it, and government forms'],
  ['subjects', 'Subjects', 'Library, health and science lists'],
  ['codes', 'Codes and categories', 'Industries, budgets, grants, elections'],
  ['ids', 'ID numbers', 'What each kind looks like'],
  ['world', 'More subject lists', 'In other languages, and more from the US'],
];

export const GROUPS: Record<Group, string> = {
  use: 'Use this term instead',
  usedfor: 'Use this one instead of',
  parent: 'Part of',
  children: 'Offices and agencies inside it',
  same: 'Same meaning',
  close: 'Nearly the same',
  // The Library of Congress publishes some of these the wrong way round, so neither side is named as the wider one.
  wider: 'One is broader than the other',
  tighter: 'One is broader than the other',
  nearby: 'A related idea',
  group: 'Belongs to',
  broader: 'Broader',
  narrower: 'Narrower',
  related: 'Related',
  members: 'What belongs to it',
  subjects: 'Subjects of this regulation',
  regulations: 'Regulations on this subject',
  cfrtitles: 'Writes rules in',
  writers: 'Agencies that write rules here',
  accounts: 'Treasury accounts under the same fiscal code',
  holders: 'Organizations under the same fiscal code',
  authority: 'The law behind it',
  allows: 'Regulations that cite it directly',
  spans: 'Inside a range of sections it cites',
  spanned: 'Regulations that cite a range around it',
  cites: 'It also cites',
  citedby: 'Also cited by',
  writes: 'Regulations it writes',
  writtenby: 'The agency behind it',
  runby: 'The agency behind it',
  forms: 'Its forms and surveys',
  changed: 'Orders it amended or extended',
  changedby: 'Orders that amended or extended it',
  ended: 'Orders it revoked or replaced',
  endedby: 'Revoked or replaced by',
  restored: 'Put back in force',
  restoredby: 'Put back in force by',
};
/** The same links as a sentence between two records. */
export const TIES: Record<Link, string> = {
  use: 'is replaced by', usedfor: 'replaces', parent: 'is part of', children: 'includes', same: 'means the same as', close: 'means nearly the same as',
  wider: 'is broader or narrower than', tighter: 'is broader or narrower than', nearby: 'is related to', group: 'belongs to', broader: 'is narrower than',
  narrower: 'is broader than', related: 'is related to', members: 'includes', subjects: 'is filed under', regulations: 'is the subject of', cfrtitles: 'writes rules in',
  writers: 'has rules written by', accounts: 'shares a Treasury fiscal code with', holders: 'shares a Treasury fiscal code with',
  authority: 'cites', allows: 'is cited as the authority for', spans: 'cites a range of sections that includes', spanned: 'is inside a range of sections cited by', cites: 'cites', citedby: 'is cited by', writes: 'writes',
  writtenby: 'is written by', runby: 'is a form or survey of', forms: 'runs', changed: 'amended or extended', changedby: 'was amended or extended by', ended: 'revoked or replaced', endedby: 'was revoked or replaced by', restored: 'put back in force', restoredby: 'was put back in force by', laws: 'was written or changed by', places: 'wrote or changed', named: 'is the House’s name for', namedby: 'goes by the name', moved: 'wrote or changed text that moved to', before: 'holds text written or changed by', became: 'was followed by', handing: 'began to hand over to', was: 'came after',
};
/** An agency that ended writes nothing now. */
export const tie = (link: Link, ended?: boolean) => (ended && link === 'writes' ? 'wrote' : ended && link === 'writtenby' ? 'was written by' : TIES[link]);
export const WROTE = 'Regulations it wrote';
/** Where the citations on each kind of record come from. */
export const CITING: Partial<Record<string, string>> = {
  usc: 'These are citations in the text of the law that the House turned into links. It leaves many out, most of all in title 26, so this list can be short of some.',
  'usc-title': 'These regulations cite a chapter or appendix of this U.S. Code title in their authority notes.',
  cfr: 'These links cover other CFR parts and U.S. Code chapters or appendices cited in regulations’ authority notes. They exclude citations in the rule text.',
};
/** The kinds of link that a record page shows in a section of its own, as headings on the map. */
export const MAP_GROUPS: Record<Link, string> = { ...GROUPS, laws: 'Laws that wrote or changed it', places: 'Code sections it wrote or changed', named: 'Code sections that go by this name', namedby: 'Names the House gives it', moved: 'Where its text moved', before: 'Laws behind its text, before it moved here', became: 'What came after it', handing: 'What is taking over its work', was: 'What came before it' };
/** One record of each list that a chain can hold. Others go by the name of their list. */
export const KINDS: Record<string, string> = { agency: 'Agency', 'ecfr-agency': 'Agency', law: 'Law', usc: 'U.S. Code section', cfr: 'Regulation', eo: 'Executive order', 'fr-topic': 'Subject' };
/** Why the House no longer counts a law's text at a Code section. The rest name the Revised Statutes or the 1939 tax code. */
const STATES: [RegExp, string][] = [[/^Rep/, 'since repealed'], [/^Elim/, 'since left out of the Code'], [/^Rev\. T/, 'numbered before the title was rewritten'], [/^I\.R\.C/, 'in the tax code of 1939']];
export const placeState = (state: string) => STATES.find(([mark]) => mark.test(state))?.[1] ?? state;
/** "Section 5", or "Sections" for a range such as "101-105" and a list. "498c-5" is one section. */
export const sectionsOf = (act: string) => {
  const [, first, last] = act.match(/^(\d+)[^,]*?(?:-| to )(\d+)[^,]*$/) ?? [];
  return `Section${act.includes(', ') && /, \d/.test(act) || Number(first) < Number(last) ? 's' : ''} ${act}`;
};
/** What became of a section. With `went`, the sentence is open, and the page ends it with the new places. */
export const uscStateText = (state?: string, went = false) => {
  switch (state) {
    case 'current': return 'It is in the current U.S. Code.';
    case 'repealed': return `It was repealed and is no longer in the current U.S. Code.${went ? ' Its text went to ' : ''}`;
    case 'transferred': return went ? 'It was transferred to ' : 'It was transferred to another place in the U.S. Code. RefSpec does not have the new number.';
    case 'omitted': return `It was omitted from the current U.S. Code.${went ? ' Its text went to ' : ''}`;
    case 'renumbered': return went ? 'It was renumbered as ' : 'It was renumbered in the U.S. Code. RefSpec does not have the new number.';
    case 'vacant': return `This section number is vacant in the current U.S. Code.${went ? ' Its text went to ' : ''}`;
    case 'reserved': return `This section number is reserved in the current U.S. Code.${went ? ' Its text went to ' : ''}`;
    default: return `It is not in force in the current U.S. Code.${went ? ' Its text went to ' : ''}`;
  }
};
/** Which way a match between lists runs. The Library of Congress publishes most of its own reversed, so only a review or the headings' own words settle it. */
export const matchDirection = (group: Group, sources: Source[]): string | null => {
  if (group === 'close' || group === 'nearby') return GROUPS[group].toLowerCase();
  if ((group === 'wider' || group === 'tighter') && sources.length > 0 && (sources.every(([kind]) => kind === 'review') || sources.some(([kind]) => kind === 'rule'))) {
    return group === 'wider' ? 'broader' : 'narrower';
  }
  return null;
};
/** Clean House popular-name section refs into balanced labels and `usc/` links (skipping non-numeric entries like `note`). */
export const namedLawLinks = (names: [string, [string, string][], ...unknown[]][]): [string, string][] => {
  const seen = new Map<string, [string, string]>();
  for (const [, places] of names) {
    for (const [title, raw] of places) {
      if (!/^\d/.test(raw)) continue;
      let label = raw;
      while (label.endsWith(')') && (label.match(/\)/g)?.length ?? 0) > (label.match(/\(/g)?.length ?? 0)) {
        label = label.slice(0, -1);
      }
      // Guard against unclosed "(" produced by older rstrip(")") reads such as "220501(a" -> key "usc/36-220501".
      const base = label.replace(/\(.*$/, '');
      while ((label.match(/\(/g)?.length ?? 0) > (label.match(/\)/g)?.length ?? 0)) {
        label += ')';
      }
      const key = `usc/${title}-${base.toLowerCase()}`;
      if (!seen.has(key)) seen.set(key, [key, `${title} U.S.C. § ${label}`]);
    }
  }
  return [...seen.values()];
};
export const CROSS: Group[] = ['same', 'close', 'wider', 'tighter', 'nearby'];

/** How far a match goes, in the words a page prints beside it. Only the first says that two records are one thing. */
export const GRADE = { same: 'Same concept', close: 'Nearly the same — not asserted identical' } as const;
/** For a record that joins a subject only because it uses the same words. data/ideas.py gives it no links and no regulations. */
export const WORDS_ONLY = 'Same words only — not stated by either publisher; excluded from connections and regulation counts';
/** Why a near match stands beside a subject and is still kept apart from it. */
export const NEAR = 'A near match says that two terms mean nearly the same thing. A near match on its own never merges subjects or creates a step between them. Its own links to broader, narrower, or related subjects can still form a step.';
/** The two ends of the first example on the path page. connect.test.ts checks each statement against the data. */
export const NEAR_EXAMPLE = 'Take Cacao, the tree, and Chocolate. No list links the two directly. The Library of Congress does link Spanish and Italian headings spelled “Cacao” to Cocoa, the product, as nearly the same. That does not make the tree the product.';

export const RIGHTS: Record<string, [string, string]> = {
  pd: ['US government work', 'Free to reuse in the United States.'],
  ccby: ['CC BY 4.0', 'Free to reuse with credit to the publisher.'],
  odcby: ['ODC-By 1.0', 'Free to reuse with credit to the publisher.'],
  bysa: ['CC BY-SA', 'Free to reuse with credit, under the same terms.'],
  bync: ['CC BY-NC', 'Free to reuse with credit, but not commercially.'],
  cc0: ['CC0', 'Free to reuse.'],
  nlm: ['NLM terms', 'Free to reuse under the National Library of Medicine’s terms.'],
  ns: ['Terms not recorded', 'Check with the publisher before you reuse it.'],
  refspec: ['CC BY 4.0', 'Written by RefSpec. Free to reuse with credit.'],
};

const DAY = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' });
export function day(date: string): string {
  if (/^\d{4}$/.test(date)) return date;
  if (/^\d{4}-\d{2}$/.test(date)) return new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${date}-01`));
  const time = Date.parse(date);
  return Number.isNaN(time) ? date : DAY.format(time);
}
export const count = (n: number) => n.toLocaleString('en-US');
export const many = (n: number, one: string, more = `${one}s`) => `${count(n)} ${n === 1 ? one : more}`;
export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
export const about = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} million` : count(n));

export function said([kind, text, date]: Source): string {
  if (kind === 'review') {
    if (text === 'RefSpec, blind cross-model') return `Matched by independent AI reviewers from different providers, ${day(date)}`;
    return `${text.endsWith('blind') ? 'Matched by RefSpec AI reviewers who worked apart' : text.endsWith('one reader') ? 'Matched by one RefSpec AI reader' : 'Decided by RefSpec'}, ${day(date)}`;
  }
  if (kind === 'rule') return `Worked out by a rule: ${text[0].toLowerCase()}${text.slice(1).replace(/\.$/, '')}`;
  // Some lists have two publishers.
  return `${text} ${/, and |National Archives and Office/.test(text) ? 'say' : 'says'} so, ${day(date)}`;
}

/** Who says that two records match, and which of the two they publish. `sides` names each end, as in "this list".
 * A review or a rule stands on neither side, so it keeps its own words. */
export function attested(source: Source, sides: [publisher: string, what: string][]): string {
  const [kind, text, date] = source;
  if (kind !== 'stated') return said(source);
  const publishers = sides.filter(([publisher]) => publisher === text);
  const side = publishers.length === 2 ? 'both lists' : publishers[0]?.[1] ?? 'neither';
  return `${text}, which publishes ${side}, says so, ${day(date)}`;
}

const LANGUAGES = new Intl.DisplayNames('en', { type: 'language' });
export function language(code: string): string {
  try {
    return LANGUAGES.of(code) ?? code;
  } catch {
    return code;
  }
}

/** Printed wherever the site says that no regulation leads to a law. */
export const ONLY_FIRST = 'Some regulations cite only the first section of a law, followed by “et seq.”, and RefSpec does not guess where that ends.';
export const LIMIT = `A regulation may still rest on it. ${ONLY_FIRST}`;
export const nth = (n: number) => `${n}${n % 100 > 10 && n % 100 < 14 ? 'th' : (['th', 'st', 'nd', 'rd'][n % 10] ?? 'th')}`;
