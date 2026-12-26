import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { gunzipSync } from 'node:zlib';
import { crc32 } from './src/text.ts';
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
