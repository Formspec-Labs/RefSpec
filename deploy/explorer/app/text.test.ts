import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { gunzipSync } from 'node:zlib';
import { test } from 'node:test';
import { split } from './src/ideas.ts';
import { citation, citationsIn, dice, fold, place, titled, tokens, yearOnly } from './src/text.ts';

const cases = JSON.parse(readFileSync(new URL('../text-cases.json', import.meta.url), 'utf8'));

test('words match the shared cases', () => {
  for (const [text, want] of cases.tokens) assert.deepEqual(tokens(text), want, text);
});

test('folded names match the shared cases', () => {
  for (const [text, want] of cases.fold) assert.equal(fold(text), want, text);
});

test('each text is filed where the shared cases say', () => {
  for (const [text, want] of cases.place) assert.deepEqual(place(text), want, text);
  // These two share a hash, which once put a French heading on Venice under a law's exact matches.
  const [law, venice] = [place('law/89-808'), place('rameau/cb160855576')];
  assert.ok(law[0] === venice[0] && law[1] !== venice[1]);
});

// Frozen pre-W1C check. Preserve its answers except for the cases listed below.
function previousCitation(text: string): string[] {
  const words = tokens(text).join(' ');
  const code = words.match(/^(\d+) (?:usc|us code)(?: (?:sec|section|s))? (\d+[a-z]*(?: \d+[a-z]*)?)/);
  if (code) {
    const written = text.match(/\d+[A-Za-z]*(?:[-–]\d+[A-Za-z]*)*(?=\D*$|\s*\()/)?.[0].replaceAll('–', '-').toLowerCase();
    return [...new Set([written, code[2].split(' ')[0]])].filter(Boolean).map((s) => `usc/${code[1]}-${s}`);
  }
  const part = words.match(/^(\d+) (?:cfr|code of federal regulations)(?: (?:part|pt|section|sec))? (\d+)/);
  if (part) {
    // Title 41 numbers its parts 60-1 and 201-1.
    const [, first, second] = text.match(/(\d+)[-–](\d+[A-Za-z]?)/) ?? [];
    return [...(first === part[2] ? [`cfr/${part[1]}-${first}-${second.toUpperCase()}`] : []), `cfr/${part[1]}-${part[2]}`];
  }
  const title = words.match(/^(?:title )?(\d+) (usc|cfr)$|^(usc|cfr) title (\d+)$/);
  if (title) return [(title[2] ?? title[3]) === 'cfr' ? `cfr-title/${title[1] ?? title[4]}-cfr` : `usc-title/${title[1] ?? title[4]}`];
  const law = words.match(/^(?:pub l|public law|pl|publ)(?: no)? (\d+) (\d+)$/);
  if (law) return [`law/${law[1]}-${law[2]}`];
  const order = text.trim().match(/^(?:e\.? ?o\.?|executive order)(?: no\.?)? ?(\d{1,2},\d{3}|\d{1,5})(-[a-z])?$/i);
  return order ? [`eo/${order[1].replace(',', '')}${(order[2] ?? '').toUpperCase()}`] : [];
}

test('legal citations find their record', () => {
  const want: Record<string, string[]> = {
    '42 U.S.C. 18001': ['usc/42-18001'],
    '42 USC § 1395w-4(b)': ['usc/42-1395w-4', 'usc/42-1395w'],
    '40 CFR part 60': ['cfr/40-60'],
    '40 CFR 60.5': ['cfr/40-60'],
    'Pub. L. 111-148': ['law/111-148'],
    'Public Law 111–148': ['law/111-148'],
    'P.L. 111-148': ['law/111-148'],
    'Public Law No. 111-148': ['law/111-148'],
    '42 USC 1395W-4': ['usc/42-1395w-4', 'usc/42-1395w'],
    '41 CFR 201-1': ['cfr/41-201-1', 'cfr/41-201'],
    'E.O. 12,866': ['eo/12866'],
    'Executive Order No. 12,866': ['eo/12866'],
    'Executive Order No. 12866': ['eo/12866'],
    'E. O. 12866': ['eo/12866'],
    'EO 10,026-a': ['eo/10026-A'],
    'title 40 cfr': ['cfr-title/40-cfr'],
    'title 42 usc': ['usc-title/42'],
    '01001': [],
    'clean water': [],
  };
  for (const [text, keys] of Object.entries(want)) {
    assert.deepEqual(previousCitation(text), keys, text);
    assert.deepEqual(citation(text), keys, text);
  }
});

test('a text is split at the longest names it holds', () => {
  const ideas = ['heart attack', 'heart', 'drinking water', 'water', 'state'];
  const find = (name: string) => (ideas.includes(name) ? ideas.indexOf(name) : undefined);
  const said = (text: string) => split(text, find).map((run) => (run.idea === undefined ? run.text : [run.text, ideas[run.idea]]));
  assert.deepEqual(said('Heart attacks and the drinking water.'), [['Heart attacks', 'heart attack'], ' and the ', ['drinking water', 'drinking water'], '.']);
  // A name does not run over a comma, and a word as common as "state" is not an idea.
  assert.deepEqual(said('The state is drinking, water too'), ['The state is drinking, ', ['water', 'water'], ' too']);
  assert.deepEqual(said(''), []);
});

test('legal spans keep trailing sections and distinguish appendix and Statutes pages from ordinary sections', () => {
  const changed = [
    'Pub. L. 111-148, § 1301', 'OMB Control No. 0579-0146', 'OMB No. 0579-0146',
    '5 U.S.C. App.', '5 U.S.C. App. § 101', '124 Stat. 119', '42 U.S.C. (1988)', '42 U.S.C. §',
  ];
  const battery = [...changed, '42 U.S.C. § 18001(a)(2) (1988)', 'OMB No. 123-456', 'Pub. L. abc', '40 CFR part'];
  assert.deepEqual(battery.filter((text) => citation(text).join() !== previousCitation(text).join()), changed);
  assert.deepEqual(citation('Pub. L. 111-148, § 1301'), ['law/111-148']);
  assert.deepEqual(citation('OMB Control No. 0579-0146'), ['omb-form/0579-0146']);
  assert.deepEqual(citation('OMB No. 0579-0146'), ['omb-form/0579-0146']);
  assert.deepEqual(citation('5 U.S.C. App.'), ['usc-title/5']);
  assert.deepEqual(citation('5 U.S.C. App. § 101'), ['usc-title/5']);
  assert.deepEqual(citation('124 Stat. 119'), ['stat/124-119']);
  assert.deepEqual(citation('42 U.S.C. (1988)'), []);
  assert.deepEqual(citation('42 U.S.C. §'), []);
  assert.deepEqual(citation('42 U.S.C. § 18001(a)(2) (1988)'), ['usc/42-18001']);
  const text = 'See Pub. L. 111-148, § 1301 and 42 U.S.C. (1988).';
  const runs = split(text, (name) => name === 'pub' ? 0 : undefined);
  assert.deepEqual(runs.filter((r) => r.citation || r.idea !== undefined), [{ text: 'Pub. L. 111-148, § 1301', citation: true }]);
  assert.equal(runs.map((r) => r.text).join(''), text);
});

test('a subject cannot span quote marks, parentheses, slashes or em dashes', () => {
  for (const boundary of ['(', ')', '"', "'", '”', '’ ', '/', '—']) {
    const runs = split(`drinking${boundary} water`, (name) => name === 'drinking water' ? 0 : undefined);
    assert.equal(runs.some((r) => r.idea !== undefined), false, boundary);
  }
  assert.ok(split("women's health", (name) => name === 'women health' ? 0 : undefined).some((r) => r.idea === 0));
});

const data = process.env.EXPLORER_DATA ?? 'site-data';
const index = join(data, 'manifest-3.json');
test('published CFR parts retain their addresses except for the previously dropped letter suffix', { skip: !existsSync(index) }, () => {
  const { version, ties } = JSON.parse(readFileSync(index, 'utf8'));
  const { parts } = JSON.parse(gunzipSync(readFileSync(join(data, version, `${ties}.bin`))).toString());
  for (const [local] of parts) {
    const text = local.replace('-', ' CFR ');
    const found = citation(text);
    assert.equal(found[0], `cfr/${local}`, text);
    if (/^\d+-\d+[a-z]$/i.test(local)) assert.deepEqual(previousCitation(text), [`cfr/${local.slice(0, -1)}`]);
    else assert.deepEqual(found, previousCitation(text), text);
  }
});

test('plural legal markers stay with their section or part throughout a passage', () => {
  for (const marker of ['§§', '§', 'secs', 'secs.', 'sec.', 'section', 'sections', 's.']) {
    const text = `42 U.S.C. ${marker} 18001-18005`;
    assert.deepEqual(citation(text), ['usc/42-18001-18005', 'usc/42-18001'], text);
    assert.deepEqual([...citationsIn(`See ${text} for details.`)].map(([span]) => span), [text]);
  }
  for (const marker of ['parts', 'part', 'pts.', 'pt', 'sections', 'section', 'secs.', 'sec', '§§', '§']) {
    const text = `40 CFR ${marker} 112.1`;
    assert.deepEqual(citation(text), ['cfr/40-112'], text);
    assert.deepEqual([...citationsIn(`See ${text} for details.`)].map(([span]) => span), [text]);
  }
});

test('only standalone searches may interpret a bare number pair as an OMB control number', () => {
  assert.deepEqual(citation('0579-0146'), ['omb-form/0579-0146']);
  assert.deepEqual(citation('1994-2024'), ['omb-form/1994-2024']);
  const text = '1994-2024, 2020–2025, 0579-0146, OMB 0579-0146 and OMB Control No. 0579-0146.';
  assert.deepEqual([...citationsIn(text)].map(([span]) => span), ['OMB 0579-0146', 'OMB Control No. 0579-0146']);
});

test('a year is neither a section nor a reason to suppress the rest of a query', () => {
  assert.ok(yearOnly(' 42 U.S.C. (1988) '));
  assert.equal(yearOnly('42 U.S.C. (1988) civil rights'), false);
  assert.deepEqual([...citationsIn('42 U.S.C. (1988) and 40 CFR 112.')].map(([span]) => span), ['40 CFR 112']);
});

test('a title has a word in either number, but not inside a longer word', () => {
  assert.ok(titled('mattresses', 'Safety standard for crib mattresses'));
  assert.ok(titled('mattresses', 'Standard for the flammability (open flame) of mattress sets'));
  assert.ok(!titled('car', 'Carpets and rugs'));
  assert.ok(!titled('crib toys', 'Safety standard for crib mattresses'));
  assert.ok(titled('evict', 'Evictions from certain subsidized projects'));
  assert.ok(!titled('flu', 'Fluoride'));
});

test('legal shorthands resolve only as complete searches, leaving contextual citations alone', () => {
  for (const text of ['Section 230', 'Sec. 230', 'SEC 230']) assert.deepEqual(citation(text), ['usc/47-230']);
  assert.deepEqual(citation('Title IX'), ['usc/20-1681', 'law/92-318']);
  assert.deepEqual(citation('40 CFR section 230'), ['cfr/40-230']);
  assert.deepEqual(citation('20 USC section 230'), ['usc/20-230']);
  for (const text of ['Title IX of another act', 'Section 2300', 'Sec. 230a', 'Section 231']) assert.deepEqual(citation(text), []);
  assert.deepEqual([...citationsIn('See section 230 and title IX of this act.')], []);
});

test('letter-pair similarity respects multiplicity and screens short lookalikes', () => {
  assert.equal(dice('aaaa', 'aa'), 0.5);
  assert.equal(dice('ab', 'ba'), 0);
  assert.ok(dice('obmacare', 'obamacare') >= 0.55);
  assert.ok(dice('watrr', 'water') < 0.55);
});
