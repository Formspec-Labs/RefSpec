import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { citation, crc32, tokens } from './src/text.ts';

const cases = JSON.parse(readFileSync(new URL('../text-cases.json', import.meta.url), 'utf8'));

test('words match the shared cases', () => {
  for (const [text, want] of cases.tokens) assert.deepEqual(tokens(text), want, text);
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
