import { describe, expect, it } from 'vitest';
import { readdirSync } from 'node:fs';
import { CARDS, EXAMPLES } from '../src/examples';

// The example menu is typed out in src/examples.ts; the recordings are files written by make_examples.py.
// Both must name the same examples, or the menu offers a file that is missing (or a new recording is never offered).
const onDisk = readdirSync(new URL('../public/examples/', import.meta.url))
  .filter((f) => f.endsWith('.trace.json')).map((f) => f.replace(/\.trace\.json$/, '')).sort();

describe('bundled examples', () => {
  it('the menu lists exactly the recordings in public/examples', () => {
    expect([...EXAMPLES].sort()).toEqual(onDisk);
  });
  it('has no duplicate entries', () => {
    expect(new Set(EXAMPLES).size).toBe(EXAMPLES.length);
  });
  it('every first-screen card opens a bundled recording', () => {
    for (const card of CARDS) expect(EXAMPLES).toContain(card.file);
  });
});
