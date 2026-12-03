// Router regressions found in users' programs: a deque of tuples (child lanes out of cell order) and an object card
// laid out below the array its port link points to. No arrow may pass over another object's name pill or id caption.
import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { buildScenes } from '../src/structures';
import { crossings } from './routing.test';

const dir = new URL('./fixtures/routing/', import.meta.url);
describe('routing repros', () => {
  for (const n of readdirSync(dir).filter((f) => f.endsWith('.json'))) it(n, () => {
    const scenes = buildScenes(parseTrace(readFileSync(new URL(n, dir), 'utf8')));
    const bad: string[] = [];
    for (const [i, s] of scenes.entries()) { const c = crossings(s); if (c.labelHits || c.crossing || c.shared) bad.push(`${i}:${c.labelHits}/${c.crossing}/${c.shared}`); }
    expect(bad, n).toEqual([]);
  }, 120_000);
});
