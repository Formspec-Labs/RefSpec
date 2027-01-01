// Search text rules, mirrored by data/text.py and held together by text-cases.json.

const INITIALS = /(?<![\p{L}\p{N}])([\p{L}\p{N}])\.(?=[\p{L}\p{N}](?:\.|(?![\p{L}\p{N}])))/gu;

/** Lowercase words without accents. "U.S.C." is one word, and so is "women's". */
export function tokens(text: string): string[] {
  const folded = text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
  return folded.replace(/['’ʼ`]/g, '').replace(INITIALS, '$1').match(/[\p{L}\p{N}]+/gu) ?? [];
}

export const STOP = new Set(('a an and are as at be by can do does for from how i in is it my of on or our that the their this to '
  + 'was were what when where which who why will with would you your').split(' '));

const TABLE = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let bit = 0; bit < 8; bit++) n = n & 1 ? (n >>> 1) ^ 0xedb88320 : n >>> 1;
  return n;
});

export function crc32(text: string | Uint8Array): number {
  let crc = ~0;
  for (const byte of typeof text === 'string' ? new TextEncoder().encode(text) : text) crc = (crc >>> 8) ^ TABLE[(crc ^ byte) & 255];
  return ~crc >>> 0;
}

/** Where a text is filed: its hash, and the hash of its bytes in reverse. Two of the six million texts often share one, never both. */
export const place = (text: string): [hash: number, check: number] => [crc32(text), crc32(new TextEncoder().encode(text).reverse())];

// Use the same grammar in a search box and inside a passage. Keep punctuation:
// "(1988)" is a year, and a subsection never replaces the section number.
const USC = /(\d+)\s+(?:u\.?\s?s\.?\s?c\.?|u\.?s\.? code)\s+(?:(app(?:endix)?\.?)\s+)?(?:(?:§§?|sec(?:tion)?s?\.?|s\.?)\s*)?(\d+[a-z]*(?:[-–]\d+[a-z]*)*)(?:\([a-z0-9]+\))*/i;
const CFR = /(\d+)\s+(?:c\.?\s?f\.?\s?r\.?|code of federal regulations)\s+(?:(?:parts?|pts?\.?|sections?|secs?\.?|§§?)\s*)?(\d+[a-z]?)(?:[-–](\d+[a-z]?))?(?:\.\d+)?(?:\([a-z0-9]+\))*/i;
const LAW = /(?:pub(?:lic)?\.?\s*l(?:aw)?\.?|p\.?\s?l\.?)(?:\s+no\.?)?\s+(\d+)(?:\s*[-–]\s*|\s+)(\d+)(?:,?\s+(?:§|sec(?:tion)?\.?)\s*\d+[a-z]*(?:\([a-z0-9]+\))*)?/i;
const ORDER = /(?:e\.? ?o\.?|executive order)(?: no\.?)? ?(\d{1,2},\d{3}|\d{1,5})(-[a-z])?/i;
const OMB = /OMB\s+(?:control\s+)?(?:(?:no\.?|number)\s*:?\s*)?(\d{4})[-–](\d{4})/i;
const BARE_CONTROL = /(\d{4})[-–](\d{4})/;
const STAT = /(\d+)\s+Stat\.?\s+(\d+)/i;
const APPENDIX = /(\d+)\s+u\.?\s?s\.?\s?c\.?\s+app(?:endix)?\.?/i;
export const isAppendix = (text: string) => APPENDIX.test(text);
const TITLE = /(?:title )?(\d+) (u\.?s\.?c\.?|c\.?f\.?r\.?)|(?:u\.?s\.?c\.?|c\.?f\.?r\.?) title (\d+)/i;
// A bare control number is indistinguishable from a year range in prose.
const inProse = [USC, CFR, LAW, ORDER, OMB, STAT, APPENDIX, TITLE];
const patterns = [...inProse, BARE_CONTROL];
const year = /\d+\s+u\.?\s?s\.?\s?c\.?\s*\(\d{4}\)/;
const justYear = new RegExp(`^\\s*${year.source}\\s*$`, 'i');
const spans = new RegExp(`\\b(?!${year.source})(?:${inProse.map((re) => re.source).join('|')})(?![\\p{L}\\p{N}])`, 'giu');
export const yearOnly = (text: string) => justYear.test(text);
export const citationsIn = (text: string) => text.matchAll(spans);

/** Leave surrounding words intact, even when the same citation occurs twice. */
export function withoutCitations(text: string, matches = [...citationsIn(text)]): string {
  if (!matches.length) return BARE_CONTROL.exec(text.trim())?.[0] === text.trim() ? '' : text;
  const pieces = [];
  let from = 0;
  for (const match of matches) {
    pieces.push(text.slice(from, match.index));
    from = match.index + match[0].length;
  }
  return [...pieces, text.slice(from)].join(' ');
}

const ABBREVIATED = /(?:\b(?:\p{Lu}|No|Nos|Inc|Dr|Mr|Ms|Mrs|St|Jr|Pub|Stat|Sec|Jan|Feb|Aug|Sept|Oct|Nov|Dec))\.$/u;
/** How an agency began or where it sits is not what it does. */
const ORIGIN = /\b(established|created|authorized|founded|organized|formed|transferred|renamed|abolished|terminated|redesignated|subagency)\b/i;
const DOES = /\b(mission|purpose|responsible|responsibility|charged with|regulates|oversees|administers|enforces|protects|provides|ensures|promotes|advises|conducts|manages|supports|coordinates|develops)\b/;
/** A sentence that leans on the one before it can't open a page. "It" is the agency under the page's own heading. */
const LEANS = /^(This|These|Those|They|Such|In addition|However|Specifically|To|As in|Since|Congress passed|It does so|The (act|law|plan|order|reorganization))\b/i;
const LONGEST_LEAD = 320;

function sentences(text: string): string[] {
  const flat = text.trim().replace(/\s+/g, ' ');
  const all: string[] = [];
  let from = 0;
  for (const stop of flat.matchAll(/[.!?][”"’')]*(?= \p{Lu}|$)/gu)) {
    const to = stop.index + stop[0].length;
    if (to < flat.length && ABBREVIATED.test(flat.slice(from, to))) continue;
    all.push(flat.slice(from, to).trim());
    from = to;
  }
  return all;
}

/** The sentence near the start of an agency's description that says what it does, or nothing. */
export const purpose = (text: string): string =>
  sentences(text).slice(0, 4).find((said, n) => said.length <= LONGEST_LEAD && !ORIGIN.test(said) && !LEANS.test(said) && (!n || DOES.test(said))) ?? '';

/** Candidate addresses, most specific first. Statutes at Large pages need a second lookup. */
export function citation(text: string): string[] {
  const input = text.trim();
  if (yearOnly(input)) return [];
  for (const pattern of patterns) {
    const match = pattern.exec(input);
    if (!match || match.index || (match[0] !== input && ![USC, CFR].includes(pattern))) continue;
    const [, a, b, c] = match;
    switch (pattern) {
      case USC: {
        // The release has titles but no standalone appendix records. Ordinary sections
        // with the same number can be entirely unrelated.
        if (b) return [`usc-title/${a}`];
        const section = c.toLowerCase().replaceAll('–', '-');
        return [...new Set([section, section.split('-')[0]])].map((s) => `usc/${a}-${s}`);
      }
      case CFR:
        // Some parts differ only by a letter. Never turn 261a into 261.
        if (/[a-z]$/i.test(b)) return [`cfr/${a}-${b}`, `cfr/${a}-${b === b.toLowerCase() ? b.toUpperCase() : b.toLowerCase()}`];
        return [...(c ? [`cfr/${a}-${b}-${c.toUpperCase()}`] : []), `cfr/${a}-${b}`];
      case LAW: return [`law/${a}-${b}`];
      case ORDER: return [`eo/${a.replace(',', '')}${(b ?? '').toUpperCase()}`];
      case BARE_CONTROL:
      case OMB: return [`omb-form/${a}-${b}`];
      case STAT: return [`stat/${a}-${b}`];
      case APPENDIX: return [`usc-title/${a}`];
      case TITLE: return tokens(input).includes('cfr') ? [`cfr-title/${a ?? c}-cfr`] : [`usc-title/${a ?? c}`];
    }
  }
  return [];
}

/** Sørensen-Dice similarity of adjacent letter pairs, counting repeated pairs only once per occurrence. */
export function dice(a: string, b: string): number {
  if (a.length < 2 || b.length < 2) return 0;
  const pairs = new Map<string, number>();
  for (let i = 1; i < a.length; i++) {
    const pair = a.slice(i - 1, i + 1);
    pairs.set(pair, (pairs.get(pair) ?? 0) + 1);
  }
  let shared = 0;
  for (let i = 1; i < b.length; i++) {
    const pair = b.slice(i - 1, i + 1);
    const count = pairs.get(pair);
    if (count) {
      shared++;
      pairs.set(pair, count - 1);
    }
  }
  return 2 * shared / (a.length + b.length - 2);
}

const singular = (word: string) =>
  word.length > 4 && word.endsWith('ies') ? `${word.slice(0, -3)}y`
  : word.length > 3 && word.endsWith('s') && !/(ss|us|is)$/.test(word) ? word.slice(0, -1)
  : word;

/** The form in which two names count as the same words: "Heart Attacks" and "heart attack". */
export const fold = (text: string) => tokens(text).map(singular).join(' ');

/** The exact index stores literal spellings, while Idea names use fold(). */
export function forms(word: string): string[] {
  if (word.length < 3 || /\d/.test(word)) return [word];
  const base = fold(word);
  if (base !== word) return [word, base, ...(/(?:oes|ches|shes|xes|sses|zes)$/.test(word) ? [word.slice(0, -2)] : [])];
  if (/(?:ch|sh|x|s|z)$/.test(word)) return [word, word + 'es'];
  const plural = /[^aeiou]y$/.test(word) ? word.slice(0, -1) + 'ies' : word + 's';
  return [word, plural, ...(word.endsWith('o') ? [word + 'es'] : [])];
}

/** What is left of a word without its ending, so that "evict" and "evicted" meet "evictions". Not "ing",
 * because molding is not mold. Null for a word too short to cut. */
export function stem(word: string): string | null {
  const cut = fold(word).replace(/(?:ion|ed)$/, '');
  return cut.length > 3 ? cut : null;
}

/** Test a word against the spellings and stems in one title. */
export function inTitle(title: string) {
  const said = tokens(title);
  const words = new Set(said);
  const stems = new Set(said.map(stem));
  stems.delete(null);
  return (word: string) => forms(word).some((form) => words.has(form)) || stems.has(stem(word));
}

/** Whether a title has every word of the text, in one spelling or another. */
export const titled = (text: string, title: string) => tokens(text).every(inTitle(title));
