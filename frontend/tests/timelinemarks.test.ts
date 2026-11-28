import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { timelineMarks } from '../src/timelinemarks';
import type { TraceEvent } from '../src/types';
const load = (n: string) => parseTrace(readFileSync(new URL(`../public/examples/${n}.trace.json`, import.meta.url), 'utf8'));

describe('timeline marks (visualization plan D2)', () => {
  it('recursion: three calls and three returns, the module itself is not marked', () => {
    const m = timelineMarks(load('03_recursion').events);
    expect(m.filter((x) => x.kind === 'call').map((x) => x.label)).toEqual(['call factorial', 'call factorial', 'call factorial']);
    expect(m.filter((x) => x.kind === 'return')).toHaveLength(3);
  });
  it('an exception is marked with its type and line', () => {
    expect(timelineMarks(load('09_exception').events).find((x) => x.kind === 'exception')?.label).toBe('ZeroDivisionError on line 3');
  });
  it('long recordings are bucketed, and an exception beats a call in the same bucket', () => {
    const base = { line: 1, heap: {}, stdout: '', stderr: '', truncated: [] };
    const events: TraceEvent[] = Array.from({ length: 1000 }, (_, i) => ({ ...base, step: i, event: i === 501 ? 'exception' : i % 2 ? 'call' : 'line',
      frames: [{ depth: 0, function: '<module>', line: 1, locals: {} }, { depth: 1, function: 'f', line: 1, locals: {} }] }));
    const m = timelineMarks(events, 100);
    expect(m.length).toBeLessThanOrEqual(100);
    expect(m.some((x) => x.index === 501 && x.kind === 'exception')).toBe(true);
  });
});
