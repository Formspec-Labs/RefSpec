import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { gunzipSync } from 'node:zlib';
import { under } from './src/data.ts';
import { crc32, fold } from './src/text.ts';
import { COLLECTIONS, GROUPS, QUESTIONS, RIGHTS } from './src/words.ts';

const data = process.env.EXPLORER_DATA ?? 'site-data';
const skip = existsSync(join(data, 'manifest.json')) ? false : 'Set EXPLORER_DATA to built data';
const manifest = skip ? null : JSON.parse(readFileSync(join(data, 'manifest.json'), 'utf8'));
const file = (name: string) => gunzipSync(readFileSync(join(data, manifest.version, `${name}.bin`)));

function record(key: string) {
  const hash = crc32(key);
  const bytes = file(`k/${hash % 2048}`);
  for (let at = 0; at < bytes.length; at += 8) {
    if (bytes.readUInt32LE(at) !== hash) continue;
    const n = bytes.readUInt32LE(at + 4);
    const part = manifest.firsts.findLastIndex((first: number) => first <= n);
    const item = JSON.parse(file(`d/${part}`).toString())[n - manifest.firsts[part]];
    if (`${manifest.lists[item.l].slug}/${item.k}` === key) return item;
  }
}

test('every suggested record exists', { skip }, () => {
  const keys = ['agency/minerals-management-service', ...QUESTIONS.flatMap((q) => q.try.map(([key]) => key))];
  assert.deepEqual(keys.filter((key) => !record(key)), []);
});

test('the words cover every list, license and kind of link', { skip }, () => {
  const slugs = new Set(manifest.lists.map((l: { slug: string }) => l.slug));
  assert.deepEqual(QUESTIONS.flatMap((q) => q.lists).filter((slug) => !slugs.has(slug)), []);
  const known = COLLECTIONS.map(([id]) => id);
  for (const list of manifest.lists) assert.ok(known.includes(list.collection) && list.rights in RIGHTS, list.slug);
  for (let part = 0; part < manifest.firsts.length; part += 97)
    for (const item of JSON.parse(file(`d/${part}`).toString())) for (const [group] of item.e ?? []) assert.ok(group in GROUPS, group);
});

const pairs = (text: string) => {
  const hash = crc32(text);
  return under(hash, Uint8Array.from(file(`${manifest.ideas.at}/k/${hash % manifest.ideas.keyFiles}`)).buffer)[0];
};
const idea = (n: number) => JSON.parse(file(`${manifest.ideas.at}/${Math.floor(n / manifest.ideas.perFile)}`).toString())[n % manifest.ideas.perFile];
const named = (name: string) => pairs(`=${fold(name)}`) ?? pairs(`~${fold(name)}`);

test('people find an idea by its everyday, official or foreign name', { skip }, () => {
  const want = { coffee: 'Coffee', 'heart attack': 'Myocardial infarction', bigfoot: 'Sasquatch', 'air pollution': 'Air pollution', コーヒー: 'Coffee', Kaffee: 'Coffee' };
  for (const [name, found] of Object.entries(want)) assert.equal(idea(named(name)!).n, found, name);
  assert.equal(named('MMS'), undefined);
});

test('everything in the house leads to its rule and its idea', { skip }, () => {
  const source = readFileSync(new URL('src/house.tsx', import.meta.url), 'utf8');
  const things = [...source.matchAll(/topic: '([^']+)', lead: '([^']+)'/g)];
  assert.equal(things.length, 18);
  for (const [, topic, lead] of things) {
    const item = record(`fr-topic/${topic}`);
    const parts = item.e.filter(([group]: [string]) => group === 'regulations').flatMap(([, , all]: [string, number[], string[][]]) => all);
    assert.ok(parts.some(([, local]: string[]) => local === lead), `${item.n}: ${lead}`);
    assert.ok(idea(named(item.n)!).r > 0, item.n);
  }
});

test('every step of every path is a link', { skip }, () => {
  const paths: [string, string][][] = JSON.parse(file(`${manifest.ideas.at}/paths`).toString());
  assert.ok(paths.length > 20);
  for (const path of paths)
    path.slice(1).forEach(([to], i) => {
      const from = idea(pairs(path[i][0])!);
      assert.ok([...(from.w ?? []), ...(from.v ?? []), ...(from.s ?? [])].some(([key]) => key === to), `${from.n} to ${to}`);
    });
});
