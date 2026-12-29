/** Ideas in shard order. Each step describes the edge into that Idea. */
type Kind = 'w' | 'v' | 's';
export interface PathStep {
  index: number;
  key: string;
  name: string;
  kind: Kind | null;
  derived: boolean;
  via?: string;
}
export type GraphNeighbor = PathStep & { kind: Kind };
type Options = { maxHops?: number; allowDerived?: boolean };

export interface IdeasGraph {
  readonly numNodes: number;
  readonly numEdges: number;
  readonly keys: readonly string[];
  readonly names: readonly string[];
  /** Defaults to 12 hops. Equal-length routes may meet at different Ideas. */
  shortestPath(startIdx: number, goalIdx: number, opts?: Options): PathStep[] | null;
  /** -1 means unreachable within the requested radius. By default visit the entire component. */
  distancesTo(goalIdx: number, opts?: Options): Int16Array;
  neighborsOf(idx: number, opts?: Pick<Options, 'allowDerived'>): GraphNeighbor[];
  suggestReachablePair(seedIdx: number, minHops?: number, maxHops?: number): [number, number, number] | null;
}

type Csr = { offsets: Uint32Array; targets: Uint32Array; meta: Uint32Array };
type Emit = (from: number, to: number, word: number) => void;
const kinds: Kind[] = ['w', 'v', 's'];
const record = (x: unknown): x is Record<string, unknown> => !!x && typeof x === 'object' && !Array.isArray(x);
const text = (x: unknown): x is string => typeof x === 'string' && x.length > 0;

// Counting by row and kind restores describe() order when reconstituting reciprocal
// links. Both passes are linear, including for a topic with thousands of children.
function indexEdges(n: number, each: (emit: Emit) => void): Csr {
  const cursor = new Uint32Array(3 * n + 1);
  each((from, _, word) => cursor[3 * from + (word & 3) + 1]++);
  for (let i = 1; i < cursor.length; i++) cursor[i] += cursor[i - 1];
  const offsets = new Uint32Array(n + 1);
  for (let i = 0; i <= n; i++) offsets[i] = cursor[3 * i];
  const targets = new Uint32Array(offsets[n]);
  const meta = new Uint32Array(offsets[n]);
  each((from, to, word) => {
    const e = cursor[3 * from + (word & 3)]++;
    targets[e] = to;
    meta[e] = word;
  });
  return { offsets, targets, meta };
}

function strings(values: unknown, n: number, unique: boolean): string[] {
  if (!Array.isArray(values) || values.length !== n || !values.every(text) || (unique && new Set(values).size !== n)) {
    throw new Error('Invalid Ideas string table');
  }
  return values;
}

/** Pass decompressed bytes, e.g. from data.ts bytes(). Never retain a mutable view of the input. */
export function parseIdeasCsr(buffer: ArrayBuffer | Uint8Array): IdeasGraph {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic = String.fromCharCode(...bytes.subarray(0, 8));
  const compact = magic === 'RFGC0001';
  const u32 = (at: number) => view.getUint32(at, true);
  if (bytes.length < 28 || (!compact && magic !== 'RFGR0001') || u32(8) !== 1 || u32(24) !== 0) {
    throw new Error('Invalid Ideas header');
  }
  const n = u32(12), edges = u32(16), bridges = u32(20);
  const width = compact ? 2 : 4;
  const end = 28 + width * (n + (compact ? 0 : 1) + 2 * edges);
  if (bridges > edges || (compact && (n > 65536 || bridges > 8191)) ||
      end + 4 > bytes.length || end + 4 + u32(end) !== bytes.length) {
    throw new Error('Invalid Ideas dimensions');
  }
  let pos = 28;
  function column(size: number) {
    const data = new Uint32Array(size);
    for (let i = 0; i < size; i++, pos += width) data[i] = compact ? view.getUint16(pos, true) : u32(pos);
    return data;
  }
  const offsets = column(compact ? n : n + 1);
  if (compact) {
    // RFGC0001 stores u16 degrees and one copy of each reciprocal pair.
    let sum = 0;
    for (let i = 0; i < n; i++) {
      sum += offsets[i];
      offsets[i] = sum;
    }
    if (sum !== edges) throw new Error('Invalid compact Ideas degrees');
  } else {
    if (offsets[0] !== 0 || offsets[n] !== edges) throw new Error('Invalid Ideas sentinel');
    for (let i = 0; i < n; i++) {
      if (offsets[i] > offsets[i + 1]) throw new Error('Invalid Ideas row offsets');
    }
  }
  const targets = column(edges), meta = column(edges);
  for (let e = 0; e < edges; e++) {
    const word = meta[e], id = word >>> 3;
    if (targets[e] >= n || (word & 3) === 3 || id > bridges || Boolean(word & 4) !== (id > 0)) {
      throw new Error('Invalid Idea edge');
    }
  }
  const labels: unknown = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes.subarray(end + 4)));
  if (!record(labels) || Object.keys(labels).length !== 3) throw new Error('Invalid Ideas labels');
  const keys = strings(labels.keys, n, true);
  const names = strings(labels.names, n, false);
  const via = strings(labels.via, bridges, true);

  const forward = compact ? indexEdges(n, (emit) => {
    let e = 0;
    for (let from = 0; from < n; from++) {
      for (; e < offsets[from]; e++) {
        const to = targets[e], word = meta[e], kind = word & 3;
        if (to === from || kind === 1 || (kind === 2 && to < from)) throw new Error('Invalid compact Idea link');
        emit(from, to, word);
        emit(to, from, kind === 0 ? word | 1 : word);
      }
    }
  }) : { offsets, targets, meta };
  // Incoming arcs retain the original forward word, even for a one-way edge.
  const reverse = indexEdges(n, (emit) => {
    for (let from = 0; from < n; from++) {
      for (let e = forward.offsets[from]; e < forward.offsets[from + 1]; e++) {
        emit(forward.targets[e], from, forward.meta[e]);
      }
    }
  });
  return ideasGraph(keys, names, via, forward, reverse);
}

function natural(x: number) {
  if (!Number.isSafeInteger(x) || x < 0) throw new RangeError('Expected a non-negative integer');
  return x;
}

function ideasGraph(keys: string[], names: string[], via: string[], forward: Csr, reverse: Csr): IdeasGraph {
  const n = keys.length;
  function check(i: number) {
    if (natural(i) >= n) throw new RangeError('Idea index out of bounds');
  }
  function step(index: number, word: number): GraphNeighbor {
    const derived = Boolean(word & 4);
    return {
      index, key: keys[index], name: names[index], kind: kinds[word & 3], derived,
      ...(derived ? { via: via[(word >>> 3) - 1] } : {}),
    };
  }

  // Synchronous queries reuse two queues. Only the returned route allocates step objects.
  function side(graph: Csr) {
    const queue = new Uint32Array(n), parent = new Int32Array(n), word = new Uint32Array(n);
    return { ...graph, queue, parent, word, head: 0, tail: 0, mark: 0 };
  }
  const left = side(forward), right = side(reverse);
  // A signed query number marks which side reached a node. A short route need
  // only touch visited nodes, even when there are millions of unrelated Ideas.
  const seen = new Int32Array(n);
  let query = 0;
  function reset(s: typeof left, root: number, mark: number) {
    s.head = 0;
    s.tail = 1;
    s.queue[0] = root;
    s.mark = mark;
    seen[root] = mark;
    s.parent[root] = root;
  }
  function route(meet: number): PathStep[] {
    const path: PathStep[] = [];
    let i = meet;
    while (i !== left.parent[i]) {
      path.push(step(i, left.word[i]));
      i = left.parent[i];
    }
    path.push({ index: i, key: keys[i], name: names[i], kind: null, derived: false });
    path.reverse();
    for (i = meet; i !== right.parent[i]; i = right.parent[i]) path.push(step(right.parent[i], right.word[i]));
    return path;
  }

  function shortestPath(start: number, goal: number, { maxHops = 12, allowDerived = true }: Options = {}) {
    check(start);
    check(goal);
    natural(maxHops);
    if (++query > 0x7fffffff) {
      seen.fill(0);
      query = 1;
    }
    reset(left, start, query);
    reset(right, goal, -query);
    if (start === goal) return route(start);
    // Expand a complete layer of the smaller frontier. Before a meeting the two
    // visited balls are disjoint, so each expansion increases the lower bound by one.
    for (let depth = 0; depth < maxHops; depth++) {
      if (left.head === left.tail || right.head === right.tail) break;
      const s = left.tail - left.head <= right.tail - right.head ? left : right;
      const end = s.tail;
      while (s.head < end) {
        const here = s.queue[s.head++];
        for (let e = s.offsets[here]; e < s.offsets[here + 1]; e++) {
          const to = s.targets[e], word = s.meta[e];
          if (seen[to] === s.mark || (!allowDerived && (word & 4))) continue;
          s.parent[to] = here;
          s.word[to] = word;
          if (seen[to] === -s.mark) return route(to);
          seen[to] = s.mark;
          s.queue[s.tail++] = to;
        }
      }
    }
    return null;
  }

  function distances(graph: Csr, root: number, { maxHops = 32767, allowDerived = true }: Options) {
    check(root);
    if (natural(maxHops) > 32767) throw new RangeError('Distance exceeds Int16 range');
    const result = new Int16Array(n).fill(-1);
    const queue = left.queue;
    result[root] = 0;
    queue[0] = root;
    let tail = 1;
    for (let head = 0; head < tail; head++) {
      const here = queue[head];
      if (result[here] >= maxHops) break;
      for (let e = graph.offsets[here]; e < graph.offsets[here + 1]; e++) {
        const to = graph.targets[e];
        if (result[to] !== -1 || (!allowDerived && (graph.meta[e] & 4))) continue;
        result[to] = result[here] + 1;
        queue[tail++] = to;
      }
    }
    return { hops: result, queue, tail };
  }

  return {
    numNodes: n, numEdges: forward.targets.length, keys, names, shortestPath,
    distancesTo: (goal, opts = {}) => distances(reverse, goal, opts).hops,
    neighborsOf(index, { allowDerived = true } = {}) {
      check(index);
      const result: GraphNeighbor[] = [];
      for (let e = forward.offsets[index]; e < forward.offsets[index + 1]; e++) {
        if (allowDerived || !(forward.meta[e] & 4)) result.push(step(forward.targets[e], forward.meta[e]));
      }
      return result;
    },
    suggestReachablePair(seed, minHops = 3, maxHops = 5) {
      natural(minHops);
      // BFS enqueues in distance order. Sample uniformly from the eligible suffix.
      const { hops, queue, tail } = distances(forward, seed, { maxHops });
      let first = 1;
      while (first < tail && hops[queue[first]] < minHops) first++;
      if (first === tail) return null;
      const goal = queue[first + Math.floor(Math.random() * (tail - first))];
      return [seed, goal, hops[goal]];
    },
  };
}

// The Viewer accepts the short catalog ID but echoes the public catalog's URN.
const catalog = 'urn:refspec:catalog:public';
const schema = 'ddk-search-graph-v2';
const origin = 'https://ddk.spicygov.ai';
type Direction = 'in' | 'out' | 'both';
export interface LiveGraphNode { dataset: string; key: (string | number)[] }
interface Filters {
  direction?: Direction;
  edgeIds?: string[];
  currentOnly?: boolean;
  asOfYear?: number | null;
  limit?: number;
}
export interface LiveGraphPathsRequest extends Filters {
  start: LiveGraphNode;
  target?: LiveGraphNode;
  targetDataset?: string;
  maxHops?: number;
  minHops?: number;
}
export interface LiveGraphNeighborsRequest extends Filters {
  node: LiveGraphNode;
  cursor?: string | null;
}
export interface LiveGraphOptions {
  baseUrl?: string;
  timeoutMs?: number;
  signal?: AbortSignal;
  enabled?: boolean;
  fetchImpl?: typeof fetch;
}
export interface LiveGraphHop {
  edgeId: string;
  direction: Direction;
  target: LiveGraphNode & { external: boolean; externalCatalog?: string };
  edgeState?: Record<string, unknown>;
  startYear?: number | null;
  endYear?: number | null;
  weight?: number;
}
export interface LiveGraphPath { hops: LiveGraphHop[]; score?: number }
export interface LiveGraphNeighborsResult {
  node: LiveGraphNode;
  neighbors: LiveGraphHop[];
  more: boolean;
  unread: boolean;
  nextCursor: string | null;
  note?: string;
  filteredWithheld?: number;
}

const direction = (v: unknown) => v === 'in' || v === 'out' || v === 'both';
const within = (v: number, low: number, high: number) => Number.isInteger(v) && v >= low && v <= high;
function node(v: unknown): v is LiveGraphNode {
  return record(v) && text(v.dataset) && !!v.dataset.trim() && Array.isArray(v.key) &&
    within(v.key.length, 1, 16) && v.key.every((part) => text(part) || Number.isSafeInteger(part));
}
function matches(v: unknown, ref: LiveGraphNode): v is LiveGraphNode {
  return node(v) && v.dataset === ref.dataset.trim() && v.key.length === ref.key.length &&
    v.key.every((part, i) => part === ref.key[i]);
}
function filters(req: Filters) {
  return (req.direction === undefined || direction(req.direction)) &&
    (req.edgeIds === undefined || (Array.isArray(req.edgeIds) && req.edgeIds.length <= 64 && req.edgeIds.every(text))) &&
    (req.currentOnly === undefined || typeof req.currentOnly === 'boolean') &&
    (req.asOfYear == null || within(req.asOfYear, 0, 9999)) &&
    (req.limit === undefined || within(req.limit, 1, 100));
}
function hop(v: unknown): v is LiveGraphHop {
  if (!record(v) || !text(v.edgeId) || !direction(v.direction) || !record(v.target) || !node(v.target)) return false;
  const target = v.target;
  return typeof target.external === 'boolean' &&
    (target.externalCatalog === undefined || (target.external && text(target.externalCatalog))) &&
    (v.edgeState === undefined || record(v.edgeState)) &&
    (v.startYear == null || Number.isInteger(v.startYear)) && (v.endYear == null || Number.isInteger(v.endYear)) &&
    (v.weight === undefined || Number.isFinite(v.weight));
}

type GraphReply = Record<string, unknown> & Pick<LiveGraphNeighborsResult, 'more' | 'unread' | 'note' | 'filteredWithheld'>;

function reply(data: unknown): data is GraphReply {
  return record(data) && data.schema_version === schema && data.catalog === catalog &&
    typeof data.more === 'boolean' && typeof data.unread === 'boolean' &&
    (data.note === undefined || text(data.note)) &&
    (data.filteredWithheld === undefined || (typeof data.filteredWithheld === 'number' &&
      Number.isSafeInteger(data.filteredWithheld) && data.filteredWithheld > 0));
}

async function readGraph(response: Response, signal: AbortSignal) {
  if (!response.ok || response.redirected || !response.body) return null;
  let remaining = 1024 * 1024;
  const bounded = response.body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      remaining -= chunk.byteLength;
      if (remaining < 0) throw new Error('Oversized graph response');
      controller.enqueue(chunk);
    },
  }), { signal });
  const bytes = await new Response(bounded).arrayBuffer();
  const data: unknown = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
  return reply(data) ? data : null;
}

// Callers can pass a displayed row or a previous hop's target. Send just its identity.
const ref = ({ dataset, key }: LiveGraphNode) => ({ dataset, key });
function commonFields({ direction, edgeIds, currentOnly, asOfYear, limit }: Filters) {
  return { direction, edgeIds, currentOnly, asOfYear, limit };
}

async function postGraph(action: 'paths' | 'neighbors', req: LiveGraphPathsRequest | LiveGraphNeighborsRequest, opts: LiveGraphOptions) {
  const { baseUrl = origin, timeoutMs = 2000, signal, fetchImpl = globalThis.fetch } = opts;
  if (opts.enabled === false || signal?.aborted || !within(timeoutMs, 1, 2147483647)) return null;
  const controller = new AbortController();
  const abort = () => controller.abort();
  const timer = setTimeout(abort, timeoutMs);
  signal?.addEventListener('abort', abort, { once: true });
  try {
    const url = new URL(baseUrl);
    const local = url.protocol === 'http:' && ['localhost', '127.0.0.1'].includes(url.hostname);
    if ((!local && url.origin !== origin) || url.username || url.password) return null;
    const stopped = new Promise<null>((resolve) =>
      controller.signal.addEventListener('abort', () => resolve(null), { once: true }));
    const request = fetchImpl(new URL('/api/graph', url).href, {
      method: 'POST', redirect: 'error', credentials: 'omit', signal: controller.signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ ...req, catalogId: 'refspec', action }),
    }).then((response) => readGraph(response, controller.signal));
    // Also bound transports that ignore abort, including a stalled response body.
    return await Promise.race([request, stopped]);
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }
}

/** An unread search cannot establish that no path exists or that a path is shortest. */
export async function liveGraphPaths(
  req: LiveGraphPathsRequest, opts: LiveGraphOptions = {},
): Promise<LiveGraphPath[] | null> {
  const { start, target, targetDataset, maxHops = target ? 6 : 2, minHops = 1 } = req;
  if (!node(start) || !filters(req) || !within(maxHops, 1, 6) || !within(minHops, 1, maxHops) ||
      (target !== undefined && (!node(target) || minHops > 1)) ||
      (targetDataset !== undefined && (!text(targetDataset) || !targetDataset.trim() ||
        (target && target.dataset.trim() !== targetDataset.trim())))) return null;
  const data = await postGraph('paths', {
    ...commonFields(req), start: ref(start), target: target && ref(target), targetDataset,
    maxHops: req.maxHops, minHops: req.minHops,
  }, opts);
  if (!data || data.unread || !matches(data.start, start) ||
      (target ? !matches(data.target, target) : data.target !== undefined) ||
      !Array.isArray(data.paths) || data.paths.length > (req.limit ?? 10) ||
      (!data.paths.length && data.filteredWithheld)) return null;
  // A targeted query from a row to itself returns a zero-hop path with score 0.
  const minimum = target && matches(target, start) ? 0 : minHops;
  const paths: LiveGraphPath[] = [];
  for (const path of data.paths) {
    if (!record(path) || !Array.isArray(path.hops) || !within(path.hops.length, minimum, maxHops) ||
        !path.hops.every(hop) ||
        (path.score !== undefined && (typeof path.score !== 'number' || !Number.isFinite(path.score)))) return null;
    const last = path.hops.at(-1)?.target;
    if (last && ((target && (last.external || !matches(last, target))) ||
        (targetDataset && last.dataset !== targetDataset.trim()))) return null;
    paths.push({ hops: path.hops, ...(path.score === undefined ? {} : { score: path.score }) });
  }
  return paths;
}

export async function liveGraphNeighbors(
  req: LiveGraphNeighborsRequest, opts: LiveGraphOptions = {},
): Promise<LiveGraphNeighborsResult | null> {
  if (!node(req.node) || !filters(req) || (req.cursor != null && typeof req.cursor !== 'string')) return null;
  const data = await postGraph('neighbors', {
    ...commonFields(req), node: ref(req.node), cursor: req.cursor,
  }, opts);
  if (!data || !matches(data.node, req.node) || !Array.isArray(data.neighbors) ||
      data.neighbors.length > (req.limit ?? 20) || !data.neighbors.every(hop) ||
      (data.nextCursor !== null && typeof data.nextCursor !== 'string')) return null;
  return {
    node: data.node, neighbors: data.neighbors, more: data.more, unread: data.unread,
    nextCursor: data.nextCursor,
    ...(data.note === undefined ? {} : { note: data.note }),
    ...(data.filteredWithheld === undefined ? {} : { filteredWithheld: data.filteredWithheld }),
  };
}
