import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { makeQuestion } from '../src/predict';
const load = (n: string) => parseTrace(readFileSync(new URL(`../public/examples/${n}.trace.json`, import.meta.url), 'utf8'));

describe('prediction questions (visualization plan D3)', () => {
  it('a reassignment becomes a value question whose answer is the next value', () => {
    const t = load('01_scalars'), lines = t.source.split('\n');
    const i = t.events.findIndex((e) => e.event === 'line' && e.line === 2);   // x = 3 is about to run, x is 1
    const q = makeQuestion(t.events, i, lines)!;
    expect(q.kind).toBe('value');
    expect(q.prompt).toBe('After line 2 runs, what will x be?');
    expect(q.answer).toBe('3');
    expect(q.options).toContain('3');
    expect(q.options).toContain('1');                  // the old value is a distractor
    expect(new Set(q.options).size).toBe(q.options.length);
  });
  it('otherwise a line question among lines this run executes', () => {
    const t = load('03_recursion'), lines = t.source.split('\n');
    const i = t.events.findIndex((e) => e.event === 'line' && e.line === 2);
    const q = makeQuestion(t.events, i, lines)!;
    expect(q.kind).toBe('line');
    expect(q.answer).toBe(`Line ${t.events[i + 1].line}: ${lines[t.events[i + 1].line - 1].trim()}`);
    expect(q.options.length).toBeGreaterThanOrEqual(2);
    expect(q.options).toContain(q.answer);
  });
  it('is deterministic and has no question past the last step', () => {
    const t = load('02_loop'), lines = t.source.split('\n');
    expect(makeQuestion(t.events, 3, lines)).toEqual(makeQuestion(t.events, 3, lines));
    expect(makeQuestion(t.events, t.events.length - 1, lines)).toBeNull();
  });
  it('the answer is not always in the same position', () => {
    const t = load('02_loop'), lines = t.source.split('\n');
    const pos = new Set(t.events.map((_, i) => makeQuestion(t.events, i, lines)).filter(Boolean).map((q) => q!.options.indexOf(q!.answer)));
    expect(pos.size).toBeGreaterThan(1);
  });
});
