import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { before, test } from 'node:test';
import { connect, linkOf, suggest, type Answer } from './src/connect.ts';
import { manifest, start } from './src/data.ts';
import { TIES } from './src/words.ts';

const data = process.env.EXPLORER_DATA ?? 'site-data';
const skip = existsSync(join(data, 'manifest.json')) ? false : 'Set EXPLORER_DATA to built data';

before(async () => {
  if (skip) return;
  globalThis.fetch = async (path) => new Response(readFileSync(join(data, String(path).replace('/data/', ''))));
  await start();
});

const EPA = 'agency/environmental-protection-agency';
const MMS = 'agency/minerals-management-service';
const WATER = 'law/95-217';
const HEALTH = 'fr-topic/019fc4eb-9000-78b8-ab06-2462919a72c4';
const ask = async (a: string, b: string) => {
  const answer = (await connect(a, b)) as Answer;
  assert.ok(answer, `${a} and ${b} exist`);
  // Whatever the answer, each step of its closest chain is a link that a record holds, and has words for the page.
  const chain = answer.found.kind === 'none' ? [] : answer.found.ways[0].chain;
  if (chain.length) assert.deepEqual([chain[0], chain.at(-1)], [a, b]);
  for (const [n, key] of chain.slice(1).entries()) assert.ok(TIES[(await linkOf(chain[n], key, answer))!.link], `${chain[n]} to ${key}`);
  return answer.found;
};
const middles = (found: Answer['found']) => (found.kind === 'none' ? [] : found.ways.map((way) => way.chain.slice(1, -1).join(' ')));

test('a regulation ties an agency, a law and a subject to each other', { skip }, async () => {
  for (const [a, b, part] of [[EPA, WATER, 'cfr/40-136'], ['law/111-148', HEALTH, 'cfr/45-155'], [EPA, 'fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327', 'cfr/40-112']]) {
    const found = await ask(a, b);
    assert.equal(found.kind, 'regulations');
    assert.ok(middles(found).some((middle) => middle.split(' ').includes(part)), `${a} to ${b} through ${part}`);
    assert.equal(middles(await ask(b, a)).length, middles(found).length, 'the order does not matter');
  }
});

test('a department reaches the rules of its offices', { skip }, async () => {
  const [first] = middles(await ask('agency/agriculture-department', 'law/101-147'));
  assert.match(first, /^agency\/food-and-nutrition-administration cfr\/7-\d+ usc\/42-/);
});

test('direct links, shared subjects and agency changes come without a regulation between', { skip }, async () => {
  assert.equal((await ask('usc/42-18001', 'law/111-148')).kind, 'direct');
  assert.equal((await ask('cfr/40-112', EPA)).kind, 'direct');
  assert.ok(middles(await ask('cfr/40-112', 'cfr/33-155')).includes('fr-topic/019fc4eb-9000-7eaf-aab4-a008922ac327'));
  const past = await ask(MMS, 'agency/marine-minerals-administration');
  assert.equal(past.kind, 'changes');
  assert.equal(middles(past)[0].split(' ').length, 2);
  assert.equal((await ask('agency/marine-minerals-administration', MMS)).kind, 'changes');
});

test('a subject in another list leads through the Federal Register’s own', { skip }, async () => {
  const [coffee] = await suggest('coffee');
  const topic = `fr-topic/${coffee.local}`;
  assert.equal(manifest.lists[coffee.list].slug, 'fr-topic');
  assert.equal((await ask('lcsh/sh85027699', topic)).kind, 'direct');
  const found = await ask('lcsh/sh85027699', 'agency/agriculture-department');
  assert.ok(found.kind === 'regulations' && found.ways[0].chain[1] === topic);
});

test('no close link says so, and names what followed an agency that is gone', { skip }, async () => {
  const none = await ask('law/111-148', EPA);
  assert.ok(none.kind === 'none' && none.counts[0] > 0 && none.counts[1] > 0);
  const gone = await ask(MMS, WATER);
  assert.ok(gone.kind === 'none' && gone.counts[0] === 0 && gone.latest[0].length > 0);
  assert.equal(await connect(EPA, 'law/0-0'), null);
});

test('typing finds the record people mean first', { skip }, async () => {
  const want = { EPA, obamacare: 'law/111-148', 'health insurance': HEALTH, '40 cfr 112': 'cfr/40-112', '42 usc 18001': 'usc/42-18001', jazz: 'lcsh/sh85069833' };
  for (const [text, key] of Object.entries(want)) {
    const [first] = await suggest(text);
    assert.equal(`${manifest.lists[first.list].slug}/${first.local}`, key, text);
  }
});

/** Pairs picked blindly should seldom connect. If many do, a connection has stopped meaning anything. */
test('few random pairs connect', { skip }, async () => {
  const { ties } = await import('./src/connect.ts');
  const all = await ties();
  const of = (slug: string) => [...all.near.keys()].filter((key) => key.startsWith(`${slug}/`));
  const [agencies, laws] = [of('agency'), of('law')];
  let hits = 0;
  for (let i = 0; i < 200; i++) if ((await connect(agencies[(i * 37) % agencies.length], laws[(i * 101) % laws.length]))!.found.kind !== 'none') hits++;
  assert.ok(hits < 20, `${hits} of 200`);
});
