import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { stepBackOver, stepOut, stepOver } from '../src/stepping';

const t = parseTrace(readFileSync(new URL('../public/examples/03_recursion.trace.json', import.meta.url), 'utf8'));
const ev = t.events, depth = (i: number) => ev[i].frames.length;

describe('debugger stepping over saved snapshots (visualization plan D1)', () => {
  it('step over the call on line 6 lands back on the module after factorial(3) returned', () => {
    const call = ev.findIndex((e) => e.event === 'line' && e.line === 6);
    const j = stepOver(ev, call)!;
    expect(depth(j)).toBe(1);
    expect(ev[j].frames[0].locals.answer).toMatchObject({ value: 6 });
  });
  it('inside a call, step over never enters a deeper frame and step out lands in the caller', () => {
    const inner = ev.findIndex((e) => e.event === 'line' && e.line === 4 && e.frames.length === 2);
    const j = stepOver(ev, inner)!;
    expect(depth(j)).toBeLessThanOrEqual(2);
    expect(ev[j].event).not.toBe('call');
    for (let k = inner + 1; k < j; k++) expect(depth(k)).toBeGreaterThan(2);
    const o = stepOut(ev, inner)!;
    expect(depth(o)).toBe(1);
  });
  it('back over is the mirror of step over', () => {
    const inner = ev.findIndex((e) => e.event === 'line' && e.line === 4 && e.frames.length === 2);
    const j = stepOver(ev, inner)!;
    expect(stepBackOver(ev, j)).toBe(inner);
  });
  it('no move at the ends', () => {
    expect(stepOver(ev, ev.length - 1)).toBeUndefined();
    expect(stepOut(ev, ev.length - 1)).toBeUndefined();
    expect(stepBackOver(ev, 0)).toBeUndefined();
  });
});
