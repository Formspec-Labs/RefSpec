import assert from 'node:assert/strict';
import { test } from 'node:test';
import { gzipSync } from 'node:zlib';
import { MANIFEST_FILE, start } from '../src/data.ts';
import { englishNames, ideaNamed, ideaOf, type Idea } from '../src/ideas.ts';
import { fold, place } from '../src/text.ts';
import { DATA_BASE } from '../src/config.ts';

test('an exact spelling selects a sibling without adding keys to the reader', async (t) => {
  const retired = 'Retired by its publisher';
  const ideas: Idea[] = [
    { k: 'fr-topic/plain', n: 'Truth in lending', m: [], r: 7, also: [['fr-topic/hyphen', 'Truth-in-lending', 3, '']] },
    { k: 'fr-topic/hyphen', n: 'Truth-in-lending', m: [], r: 3, also: [['fr-topic/plain', 'Truth in lending', 7, '']] },
    { k: 'lcsh/art', n: 'Art', m: [], also: [['lcsh/arts', 'Arts']] },
    { k: 'lcsh/arts', n: 'Arts', m: [] },
    { k: 'lcsh/alcohols', n: 'Alcohols', m: [], also: [['lcsh/alcohol', 'Alcohol']] },
    { k: 'lcsh/alcohol', n: 'Alcohol', m: [] },
    { k: 'lcsh/current', n: 'Industries', m: [], also: [['lcsh/old', 'Industries', 0, retired]] },
    { k: 'lcsh/old', n: 'Industries', m: [], st: retired, also: [['lcsh/current', 'Industries']] },
    { k: 'lcsh/fine', n: 'Fine art', m: [], also: [['lcsh/fine-arts', 'Fine arts']] },
    { k: 'lcsh/fine-arts', n: 'Fine arts', m: [] },
  ];
  const keys = ideas.map(({ k }, n) => [...place(k), n]);
  for (let n = 0; n < ideas.length; n += 2) keys.push([...place('=' + fold(ideas[n].n)), n]);
  const index = new Uint32Array(keys.sort((a, b) => a[0] - b[0]).flat());
  const requests: string[] = [];
  t.mock.method(globalThis, 'fetch', async (path: string) => {
    if (path === `${DATA_BASE}${MANIFEST_FILE}`) return Response.json({
      format: 3, avgLength: 1, version: 'fixture', lists: [], ideas: { at: 'ideas', keyFiles: 1, perFile: 1 },
    });
    const file = path.slice(`${DATA_BASE}fixture/ideas/`.length, -4);
    requests.push(file);
    return new Response(gzipSync(file === 'k/0' ? index : JSON.stringify([ideas[Number(file)]])));
  });
  await start();
  const find = await englishNames();
  assert.equal(find(fold('Truth-in-lending')), 0);
  assert.deepEqual(requests, ['k/0']);
  assert.deepEqual(await ideaNamed('  TRUTH   in\tlending '), ideas[0]);
  assert.deepEqual(await ideaNamed('Truth, in lending'), ideas[0]);
  assert.deepEqual(requests, ['k/0', '0']);
  assert.deepEqual(await ideaNamed('  TRUTH-in-LENDING '), ideas[1]);
  assert.deepEqual(requests, ['k/0', '0', '1']);
  assert.equal((await ideaNamed('Arts'))?.k, 'lcsh/arts');
  assert.equal((await ideaNamed('  FINE  \t Arts  '))?.k, 'lcsh/fine-arts');
  assert.equal((await ideaNamed('Alcohol'))?.k, 'lcsh/alcohol');
  assert.deepEqual(await ideaNamed('industries'), ideas[6]);
  assert.deepEqual(await ideaOf('lcsh/old'), ideas[7]);
});
