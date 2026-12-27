// Search text rules, mirrored by data/text.py and held together by text-cases.json.

const INITIALS = /(?<![\p{L}\p{N}])([\p{L}\p{N}])\.(?=[\p{L}\p{N}](?:\.|(?![\p{L}\p{N}])))/gu;

/** Lowercase words without accents. "U.S.C." is one word, and so is "women's". */
export function tokens(text: string): string[] {
  const folded = text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
  return folded.replace(/['’ʼ`]/g, '').replace(INITIALS, '$1').match(/[\p{L}\p{N}]+/gu) ?? [];
}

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

/** Record keys that a written legal citation points at, such as "42 U.S.C. 18001". */
export function citation(text: string): string[] {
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

const singular = (word: string) =>
  word.length > 4 && word.endsWith('ies') ? `${word.slice(0, -3)}y`
  : word.length > 3 && word.endsWith('s') && !/(ss|us|is)$/.test(word) ? word.slice(0, -1)
  : word;

/** The form in which two names count as the same words: "Heart Attacks" and "heart attack". */
export const fold = (text: string) => tokens(text).map(singular).join(' ');
