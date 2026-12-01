import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { buildCallTree } from '../src/calltree';
import { lineCounts, repeatNote, runCost } from '../src/cost';

const load = (name: string) => parseTrace(readFileSync(new URL(`../public/examples/${name}.trace.json`, import.meta.url), 'utf8'));
const cost = (name: string) => { const t = load(name); return runCost(t.events, buildCallTree(t.events)); };

describe('line counts (worked out from the programs)', () => {
  it('a loop body runs once per pass: total = 0; for i in range(3): total += i', () => {
    const t = load('02_loop');
    expect(Object.fromEntries(lineCounts(t.events, t.events.length))).toEqual({ 1: 1, 2: 4, 3: 3 });   // the for line runs a 4th time to stop
  });
  it('counts only the lines that ran before the step: the line about to run is not counted yet', () => {
    const t = load('02_loop');
    const first3 = t.events.findIndex((e) => e.event === 'line' && e.line === 3);
    expect(lineCounts(t.events, first3).get(3)).toBeUndefined();
    expect(lineCounts(t.events, first3 + 1).get(3)).toBe(1);
    expect(lineCounts(t.events, 0).size).toBe(0);
  });
});

describe('cost of a whole run', () => {
  it('naive fib(5): 15 calls, 6 different arguments, recursion 5 deep, the base-case check (line 2) the hottest', () => {
    const c = cost('17_fibonacci_tree');
    const fib = c.functions.find((f) => f.fn === 'fib')!;
    expect([fib.calls, fib.distinct, fib.repeats, fib.maxDepth]).toEqual([15, 6, 9, 5]);
    expect(c.calls).toBe(15);
    expect(c.maxDepth).toBe(5);
    // Every call runs line 2 (if n < 2); the 7 calls with n >= 2 also run line 4, the 8 with n < 2 run line 3.
    expect(c.hottest.slice(0, 3)).toEqual([{ line: 2, count: 15 }, { line: 4, count: 7 }, { line: 3, count: 8 }].sort((a, b) => b.count - a.count || a.line - b.line));
    expect(fib.lines).toBe(15 + 8 + 7);
    expect(repeatNote(fib)).toBe('fib was called 15 times with only 6 different arguments: 9 calls repeated work already done. '
      + 'If fib has no side effects, remembering its results (memoization) would avoid them.');
  });
  it('factorial(3): no repeats, so no note; the program itself is listed first and never counts as a repeat', () => {
    const c = cost('03_recursion');
    expect(c.functions.map((f) => f.fn)).toEqual(['<module>', 'factorial']);
    const fact = c.functions[1];
    expect([fact.calls, fact.distinct, fact.repeats, fact.maxDepth]).toEqual([3, 3, 0, 3]);
    expect(repeatNote(fact)).toBeNull();
    expect(repeatNote(c.functions[0])).toBeNull();
  });
  it('C++ works the same way: fact(4) is 4 calls, 4 deep', () => {
    const c = cost('cpp_03_recursion');
    const fact = c.functions.find((f) => f.fn === 'fact')!;
    expect([fact.calls, fact.repeats, fact.maxDepth]).toEqual([4, 0, 4]);
    expect(c.functions[0]).toMatchObject({ fn: 'main', top: true });
  });
  it('every line step is attributed to exactly one function', () => {
    for (const name of ['17_fibonacci_tree', '12_linked_list_insert', 'cpp_04_binary_tree_insert']) {
      const c = cost(name);
      expect(c.functions.reduce((s, f) => s + f.lines, 0)).toBe(c.lines);
    }
  });
});
