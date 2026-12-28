import assert from 'node:assert/strict';
import { test } from 'node:test';
import { pickWordFiles } from './src/data.ts';
import { shouldShowIdeaFirst, split } from './src/ideas.ts';
import { fold } from './src/text.ts';
import { matchDirection, namedLawLinks, uscStateText } from './src/words.ts';

test('pickWordFiles skips LCSH numeric sh buckets for alphabetic words', () => {
  const words = [
    'sa',
    'sh',
    'sh00001000',
    'sh00005000',
    'sh85000100',
    'sh85020000',
    'sh85040000',
    'sh85060000',
    'sh85080000',
    'sh85100000',
    'sh85120000',
    'sh85140000',
    'sh90000000',
    'sh95000000',
    'sh99000000',
    'shadow',
    'shelter',
    'short',
    'si',
  ];
  const picked = pickWordFiles(words, 'shlter', 12);
  const labels = picked.map((i) => words[i]);
  assert.ok(labels.includes('shelter'), labels.join(', '));
  assert.ok(!labels.includes('sh00001000'), labels.join(', '));
});

test('shouldShowIdeaFirst puts exact agency, law, or regulation matches ahead of subject ideas', () => {
  assert.equal(shouldShowIdeaFirst(true, ['agencies']), false);
  assert.equal(shouldShowIdeaFirst(true, ['laws']), false);
  assert.equal(shouldShowIdeaFirst(true, ['regulations']), false);
  assert.equal(shouldShowIdeaFirst(true, ['subjects']), true);
  assert.equal(shouldShowIdeaFirst(true, []), true);
  assert.equal(shouldShowIdeaFirst(false, ['subjects']), false);
});

test('uscStateText distinguishes repealed, transferred, omitted, and renumbered sections', () => {
  assert.equal(uscStateText('current'), 'It is in the current U.S. Code.');
  assert.match(uscStateText('renumbered'), /renumbered/i);
  assert.match(uscStateText('transferred'), /transferred/i);
  assert.match(uscStateText('omitted'), /omitted/i);
  assert.match(uscStateText('repealed'), /repealed/i);
  assert.match(uscStateText('vacant'), /vacant/i);
  assert.match(uscStateText('reserved'), /reserved/i);
  assert.match(uscStateText('gone'), /not in force/i);
});

test('matchDirection names broader/narrower only for RefSpec-reviewed matches', () => {
  assert.equal(matchDirection('wider', [['review', 'RefSpec, blind', '2026-12-26']]), 'broader');
  assert.equal(matchDirection('tighter', [['review', 'RefSpec, blind', '2026-12-26']]), 'narrower');
  assert.equal(matchDirection('wider', [['stated', 'Library of Congress', '2026-01-01']]), null);
  assert.equal(matchDirection('tighter', [['stated', 'Library of Congress', '2026-01-01']]), null);
  assert.equal(matchDirection('close', [['stated', 'Library of Congress', '2026-01-01']]), 'nearly the same');
});

test('Read page ignores Federal Register boilerplate words like dates, agency, relies, and bars', () => {
  // Mirror the real idea index, which stores folded (singularized) keys.
  const rawIdeas = ['dates', 'agency', 'relies', 'bars', 'food labeling'];
  const index = new Map(rawIdeas.map((label, i) => [fold(label), i]));
  assert.equal(fold('relies'), 'rely');
  assert.equal(fold('dates'), 'date');
  assert.equal(fold('bars'), 'bar');
  assert.equal(fold('agency'), 'agency');
  const runs = split('DATES: The Agency relies on Pub. L. 101-535 regarding bars and food labeling.', (name) => index.get(name));
  const matched = runs.filter((r) => r.idea !== undefined).map((r) => rawIdeas[r.idea!]);
  assert.deepEqual(matched, ['food labeling']);
});

test('namedLawLinks normalizes unbalanced and balanced subsection refs into valid usc links', () => {
  assert.deepEqual(
    namedLawLinks([
      ['Ted Stevens Olympic and Amateur Sports Act', [['36', '220501(a']]],
      ['Department of Agriculture Organic Act', [['7', '2201)'], ['7', '2201']]],
      ['Anti-Deficiency Act', [['31', 'note']]],
      ['Freedom of Information Act', [['5', '552']]],
    ]),
    [
      ['usc/36-220501', '36 U.S.C. § 220501(a)'],
      ['usc/7-2201', '7 U.S.C. § 2201'],
      ['usc/5-552', '5 U.S.C. § 552'],
    ],
  );
  assert.deepEqual(
    namedLawLinks([['Ted Stevens Olympic and Amateur Sports Act', [['36', '220501(a)']]]]),
    [['usc/36-220501', '36 U.S.C. § 220501(a)']],
  );
});
