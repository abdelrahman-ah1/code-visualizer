import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { activePath, buildCallTree, callLabel, resultLabel, stateAt } from '../src/calltree';
import type { TraceEvent, Value } from '../src/types';

const load = (name: string) => parseTrace(readFileSync(new URL(`../public/examples/${name}.trace.json`, import.meta.url), 'utf8'));
const labels = (name: string) => {
  const t = load(name), tree = buildCallTree(t.events), last = t.events.length - 1;
  return tree.nodes.map((n) => `${'  '.repeat(n.depth)}${callLabel(n, t.events)} ${resultLabel(n, last, last, t.complete)}`);
};
const int = (value: number): Value => ({ kind: 'scalar', type: 'int', value });

describe('call tree from real recordings (expected values worked out from the programs)', () => {
  it('factorial(3): a chain of three calls, returning 1, 2 and 6', () => {
    expect(labels('03_recursion')).toEqual([
      'program finished', '  factorial(n=3) → 6', '    factorial(n=2) → 2', '      factorial(n=1) → 1',
    ]);
  });
  it('naive fib(5): 15 calls, and every call after the first fib(3), fib(2), fib(1) or fib(0) is a repeat', () => {
    const t = load('17_fibonacci_tree'), tree = buildCallTree(t.events);
    const calls = tree.nodes.filter((n) => n.depth > 0);
    expect(calls).toHaveLength(15);                                   // fib(5) makes 15 calls in all
    expect(calls.filter((n) => n.repeatOf !== undefined)).toHaveLength(15 - 6);   // only 6 distinct calls: fib(0)..fib(5)
    const root = calls[0];
    expect(callLabel(root, t.events)).toBe('fib(n=5)');
    expect(resultLabel(root, t.events.length - 1, t.events.length - 1, t.complete)).toBe('→ 5');
    expect(tree.depth).toBe(5);                                      // program, fib(5), fib(4), fib(3), fib(2), fib(1)
  });
  it('C++ fact(4): main, then four nested calls returning 1, 2, 6 and 24', () => {
    expect(labels('cpp_03_recursion')).toEqual([
      'main() → 0', '  fact(n=4) → 24', '    fact(n=3) → 6', '      fact(n=2) → 2', '        fact(n=1) → 1',
    ]);
  });
  it('C++ ignores the <globals> pseudo-frame and locals that have no value yet', () => {
    const t = load('cpp_02_arrays_structs'), tree = buildCallTree(t.events);
    expect(tree.nodes[0].fn).toBe('main');
    const sum = tree.nodes.find((n) => n.fn === 'sum')!;
    expect(sum.args.map(([k]) => k)).toEqual(['a', 'n']);             // `s` is declared later: uninitialised at the call
  });
  it('simple view names an object argument by its type', () => {
    const t = load('cpp_04_binary_tree_insert'), tree = buildCallTree(t.events);
    const second = tree.nodes.filter((n) => n.fn === 'insert')[1];
    expect(callLabel(second, t.events, 'null')).toMatch(/^insert\(r=o\d+, k=2\)$/);
    expect(callLabel(second, t.events, 'null', true)).toBe('insert(r=a T, k=2)');
  });
});

describe('stepping through the tree', () => {
  it('the active path follows the stack, and later calls are still in the future', () => {
    const t = load('03_recursion'), tree = buildCallTree(t.events);
    const at = t.events.findIndex((e) => e.event === 'call' && e.frames.at(-1)!.locals.n?.kind === 'scalar' && (e.frames.at(-1)!.locals.n as { value: number }).value === 2);
    const path = activePath(tree, at);
    expect(path.map((id) => callLabel(tree.nodes[id], t.events))).toEqual(['program', 'factorial(n=3)', 'factorial(n=2)']);
    expect(stateAt(tree, path[2], at, path)).toBe('current');
    expect(stateAt(tree, path[1], at, path)).toBe('active');
    const last = tree.nodes.find((n) => callLabel(n, t.events) === 'factorial(n=1)')!;
    expect(stateAt(tree, last.id, at, path)).toBe('future');
    expect(resultLabel(tree.nodes[path[2]], at, t.events.length - 1, t.complete)).toBe('running');
  });
  it('nodes keep their place: layout is computed once for the whole run, a parent centred over its children', () => {
    const t = load('17_fibonacci_tree'), tree = buildCallTree(t.events);
    for (const n of tree.nodes) if (n.children.length) {
      const xs = n.children.map((c) => tree.nodes[c].x);
      expect(n.x).toBe((xs[0] + xs[xs.length - 1]) / 2);
    }
    const leaves = tree.nodes.filter((n) => !n.children.length).map((n) => n.x);
    expect(leaves).toEqual([...leaves].sort((a, b) => a - b));       // leaves left to right in call order
  });
});

describe('edge cases', () => {
  const ev = (step: number, event: TraceEvent['event'], fns: string[], extra: Partial<TraceEvent> = {}, locals: Record<string, Value> = {}): TraceEvent => ({
    step, event, line: step + 1, frames: fns.map((f, depth) => ({ depth, function: f, line: 1, locals: depth === fns.length - 1 ? locals : {} })),
    heap: {}, stdout: '', stderr: '', truncated: [], ...extra,
  });
  it('a call ended by an exception says "raised", and the caller that did not catch it too', () => {
    const events = [ev(0, 'call', ['<module>']), ev(1, 'call', ['<module>', 'f'], {}, { x: int(0) }),
      ev(2, 'exception', ['<module>', 'f'], { exception_type: 'ZeroDivisionError' }),
      ev(3, 'return', ['<module>', 'f'], { return_value: { kind: 'scalar', type: 'NoneType', value: null } }),
      ev(4, 'exception', ['<module>'], { exception_type: 'ZeroDivisionError' })];
    const tree = buildCallTree(events);
    expect(resultLabel(tree.nodes[1], 4, 4, false)).toBe('raised ZeroDivisionError');
    expect(tree.nodes[1].returnValue).toBeUndefined();
  });
  it('an exception caught inside the call does not mark it', () => {
    const events = [ev(0, 'call', ['<module>']), ev(1, 'call', ['<module>', 'f']),
      ev(2, 'exception', ['<module>', 'f'], { exception_type: 'KeyError' }), ev(3, 'line', ['<module>', 'f']),
      ev(4, 'return', ['<module>', 'f'], { return_value: int(7) }), ev(5, 'line', ['<module>'])];
    expect(resultLabel(buildCallTree(events).nodes[1], 5, 5, true)).toBe('→ 7');
  });
  it('a C++ one-line function (no return event) closes when the stack gets shallower', () => {
    const events = [ev(0, 'call', ['main']), ev(1, 'call', ['main', 'sq'], {}, { x: int(3) }), ev(2, 'line', ['main'])];
    const tree = buildCallTree(events);
    expect(tree.nodes[1].end).toBe(2);
    expect(resultLabel(tree.nodes[1], 2, 2, true)).toBe('returned');
  });
  it('a call still open when an incomplete recording ends did not finish', () => {
    const events = [ev(0, 'call', ['<module>']), ev(1, 'call', ['<module>', 'loop']), ev(2, 'line', ['<module>', 'loop'])];
    const tree = buildCallTree(events);
    expect(resultLabel(tree.nodes[1], 2, 2, false)).toBe('did not finish');
    expect(resultLabel(tree.nodes[1], 1, 2, false)).toBe('running');
  });
  it('a recording that starts inside nested calls names each level by its own frame', () => {
    const tree = buildCallTree([ev(0, 'line', ['<module>', 'outer', 'inner'])]);
    expect(tree.nodes.map((n) => n.fn)).toEqual(['<module>', 'outer', 'inner']);
  });
  it('calls already running when a recording starts partway show no arguments and repeat nothing', () => {
    // Start at a line inside fib(2), called from fib(3): by then fib(2)'s locals are not its arguments.
    const events = [ev(0, 'line', ['<module>', 'fib', 'fib'], {}, { n: int(2), half: int(1) }),
      ev(1, 'call', ['<module>', 'fib', 'fib', 'fib'], {}, { n: int(1) }), ev(2, 'return', ['<module>', 'fib', 'fib', 'fib'], { return_value: int(1) }),
      ev(3, 'call', ['<module>', 'fib', 'fib', 'fib'], {}, { n: int(1) })];
    const tree = buildCallTree(events);
    expect(tree.nodes.map((n) => callLabel(n, events))).toEqual(['program', 'fib(…)', 'fib(…)', 'fib(n=1)', 'fib(n=1)']);
    expect(tree.nodes.map((n) => n.repeatOf)).toEqual([undefined, undefined, undefined, undefined, 3]);
  });
});
