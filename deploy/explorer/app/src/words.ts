import type { Group, Source } from './data.ts';

export interface Question { path: string; icon: string; ask: string; hint: string; box: string; go?: string; lists: string[]; none: string; try: [key: string, label: string][] }
export const QUESTIONS: Question[] = [
  { path: '/agency/', icon: 'agencies', ask: 'What happened to an agency?', hint: 'See renames, splits and mergers, with dates', box: 'Agency name or initials', lists: ['agency', 'court'], none: 'No agency or court has that name.',
    try: [['agency/minerals-management-service', 'Minerals Management Service'], ['agency/immigration-and-naturalization-service', 'Immigration and Naturalization Service'], ['agency/thrift-supervision-office', 'Thrift Supervision Office'], ['agency/environmental-protection-agency', 'Environmental Protection Agency']] },
  { path: '/writes/', icon: 'regulations', ask: 'Which regulations does an agency write?', hint: 'Pick an agency and get its rules and the laws behind them', box: 'Agency name or initials', lists: ['agency', 'ecfr-agency'], none: 'No agency has that name.',
    try: [['agency/environmental-protection-agency', 'Environmental Protection Agency'], ['agency/food-and-drug-administration', 'Food and Drug Administration'], ['agency/federal-aviation-administration', 'Federal Aviation Administration'], ['agency/national-park-service', 'National Park Service']] },
  { path: '/rules/', icon: 'regulations', ask: 'Which regulations cover a subject?', hint: 'Pick a subject and get the parts of the CFR', box: 'Subject, such as oil pollution', lists: ['fr-topic'], none: 'The Federal Register has no subject with that name.',
    try: [['fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327', 'Oil pollution'], ['fr-topic/019fc4eb-9000-7ba4-befc-672a360c3815', 'Water supply'], ['fr-topic/019fc4eb-9000-7a64-bca1-d6de76bfc007', 'Food labeling'], ['fr-topic/019fc4eb-9000-7396-93ca-4c9595ee7c43', 'Student aid']] },
  { path: '/why/', icon: 'laws', ask: 'What law allows this regulation?', hint: 'See the authority that each CFR part cites', box: 'Name or number, such as 40 CFR 112', lists: ['cfr'], none: 'No CFR part here has that name or number.',
    try: [['cfr/40-112', '40 CFR 112, oil pollution prevention'], ['cfr/21-101', '21 CFR 101, food labeling'], ['cfr/29-1910', '29 CFR 1910, workplace safety'], ['cfr/14-107', '14 CFR 107, small drones']] },
  { path: '/code/', icon: 'ids', ask: 'What is this code or number?', hint: 'Paste it and see what it could be', box: 'Paste a code or number', go: 'Check', lists: [], none: 'No record or ID format here fits that.', try: [] },
  { path: '/law/', icon: 'laws', ask: 'Where did a law end up in the U.S. Code?', hint: 'Use its popular name, such as Obamacare', box: 'Popular name or public law number', lists: ['law'], none: 'No law here has that name.',
    try: [['law/111-148', 'Patient Protection and Affordable Care Act'], ['law/116-136', 'CARES Act'], ['law/107-56', 'USA PATRIOT Act'], ['law/104-191', 'HIPAA']] },
];
export const COLLECTIONS: [id: string, name: string, about: string][] = [
  ['agencies', 'Agencies and courts', 'Names, histories and codes'],
  ['laws', 'Laws and the U.S. Code', 'Popular names, executive orders and every section'],
  ['regulations', 'Regulations', 'CFR parts, the laws behind them, and government forms'],
  ['subjects', 'Subjects', 'Library, health and science lists'],
  ['codes', 'Codes and categories', 'Industries, budgets, grants, elections'],
  ['ids', 'ID numbers', 'What each kind looks like'],
  ['world', 'Other countries’ lists', 'Terms that match a US subject'],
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
  accounts: 'Treasury accounts',
  holders: 'Held by',
  authority: 'The law behind it',
  allows: 'Regulations that rely on it',
  writes: 'Regulations it writes',
  writtenby: 'Who writes it',
};
export const CROSS: Group[] = ['same', 'close', 'wider', 'tighter', 'nearby'];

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
  if (kind === 'review') return `${text.endsWith('blind') ? 'Matched by RefSpec AI reviewers who worked apart' : 'Checked by RefSpec reviewers'}, ${day(date)}`;
  if (kind === 'rule') return `Worked out by a rule: ${text[0].toLowerCase()}${text.slice(1).replace(/\.$/, '')}`;
  return `${text} says so, ${day(date)}`;
}

const LANGUAGES = new Intl.DisplayNames('en', { type: 'language' });
export function language(code: string): string {
  try {
    return LANGUAGES.of(code) ?? code;
  } catch {
    return code;
  }
}
