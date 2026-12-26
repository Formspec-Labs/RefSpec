import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { split } from './src/ideas.ts';
import { citation, crc32, fold, tokens } from './src/text.ts';

const cases = JSON.parse(readFileSync(new URL('../text-cases.json', import.meta.url), 'utf8'));

test('words match the shared cases', () => {
  for (const [text, want] of cases.tokens) assert.deepEqual(tokens(text), want, text);
});

test('folded names match the shared cases', () => {
  for (const [text, want] of cases.fold) assert.equal(fold(text), want, text);
});

test('hashes match the shared cases', () => {
  for (const [text, want] of cases.crc32) assert.equal(crc32(text), want, text);
});

test('legal citations find their record', () => {
  const want: Record<string, string[]> = {
    '42 U.S.C. 18001': ['usc/42-18001'],
    '42 USC § 1395w-4(b)': ['usc/42-1395w-4', 'usc/42-1395w'],
    '40 CFR part 60': ['cfr/40-60'],
    '40 CFR 60.5': ['cfr/40-60'],
    'Pub. L. 111-148': ['law/111-148'],
    'Public Law 111–148': ['law/111-148'],
    'P.L. 111-148': ['law/111-148'],
    'title 42 usc': ['usc-title/42'],
    '01001': [],
    'clean water': [],
  };
  for (const [text, keys] of Object.entries(want)) assert.deepEqual(citation(text), keys, text);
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
