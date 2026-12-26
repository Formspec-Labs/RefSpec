import type { Group, Source } from './data.ts';

export const COLLECTIONS: [id: string, name: string, about: string][] = [
  ['agencies', 'Agencies and courts', 'Who they are, what they used to be called, and the codes each system files them under.'],
  ['laws', 'Laws and the U.S. Code', 'Acts by their popular names, and every section of the Code they became.'],
  ['regulations', 'Regulations', 'The Code of Federal Regulations, its subjects, and the steps a rule goes through.'],
  ['subjects', 'Subjects', 'The big subject lists that libraries, health and science agencies use, linked to each other.'],
  ['codes', 'Codes and categories', 'Industries, products, budgets, grants, elections, jobs and more.'],
  ['ids', 'ID numbers', 'What each kind of government ID looks like, and a tool that tells you what one might be.'],
  ['world', 'Other countries’ subject lists', 'Terms from other libraries that match a subject in the lists above.'],
];

export const GROUPS: Record<Group, string> = {
  use: 'Use this term instead',
  usedfor: 'Use this one instead of',
  parent: 'Part of',
  children: 'Offices and agencies inside it',
  same: 'Same meaning',
  close: 'Nearly the same',
  wider: 'A wider idea',
  tighter: 'A narrower idea',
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
export const about = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} million` : count(n));

export function said([kind, text, date]: Source): string {
  if (kind === 'review') return `Checked by RefSpec reviewers, ${day(date)}`;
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
