// What a run cost: how many times each line ran, and per function how many calls, how many of them repeated a call
// already made with the same arguments, how deep it recursed and how many lines ran inside it.
// Pure functions of one recording, no React and no DOM. They describe THIS run (this input), not how the work grows
// with the input: that needs several runs at different sizes.
//
// Timing: a `line` event is recorded before its line runs, so "ran N times before step i" counts the line events
// before i; the line about to run at step i is not counted yet.
import type { TraceEvent } from './types';
import type { CallTree } from './calltree';

// Line number -> how many times it ran before the step `before` (all of the run when before = events.length).
export function lineCounts(events: readonly TraceEvent[], before: number): Map<number, number> {
  const out = new Map<number, number>();
  for (let i = 0; i < Math.min(before, events.length); i++) {
    const e = events[i];
    if (e.event === 'line') out.set(e.line, (out.get(e.line) ?? 0) + 1);
  }
  return out;
}

export interface FunctionCost {
  fn: string;          // '<module>' or main for the program itself
  top: boolean;        // the program itself, not a function it called
  calls: number;
  distinct: number;    // calls with different arguments
  repeats: number;     // calls - distinct: calls made again with arguments already seen
  maxDepth: number;    // most activations of this function on the stack at once (1 = no recursion)
  lines: number;       // lines that ran with this function as the innermost call
}

export interface RunCost {
  lines: number;       // line steps in the whole recording
  calls: number;       // function calls (the program itself not counted)
  maxDepth: number;    // deepest nesting of calls below the program
  functions: FunctionCost[];
  hottest: { line: number; count: number }[];
}

export function runCost(events: readonly TraceEvent[], tree: CallTree, hottestCount = 5): RunCost {
  const byFn = new Map<string, FunctionCost>(), keys = new Map<string, Set<string>>();
  for (const n of tree.nodes) {
    const top = n.depth === 0;
    const f = byFn.get(n.fn) ?? { fn: n.fn, top, calls: 0, distinct: 0, repeats: 0, maxDepth: 0, lines: 0 };
    byFn.set(n.fn, f);
    f.calls++;
    (keys.get(n.fn) ?? keys.set(n.fn, new Set()).get(n.fn)!).add(n.key);
    let depth = 1;
    for (let p = n.parent; p !== null; p = tree.nodes[p].parent) if (tree.nodes[p].fn === n.fn) depth++;
    f.maxDepth = Math.max(f.maxDepth, depth);
  }
  for (const [fn, f] of byFn) { f.distinct = keys.get(fn)!.size; f.repeats = f.top ? 0 : f.calls - f.distinct; }
  let lines = 0;
  events.forEach((e, i) => {
    if (e.event !== 'line') return;
    lines++;
    const id = tree.topAt[i];
    if (id >= 0) byFn.get(tree.nodes[id].fn)!.lines++;
  });
  const counts = lineCounts(events, events.length);
  const hottest = [...counts].map(([line, count]) => ({ line, count }))
    .sort((a, b) => b.count - a.count || a.line - b.line).slice(0, hottestCount);
  const functions = [...byFn.values()].sort((a, b) => Number(b.top) - Number(a.top) || b.calls - a.calls || a.fn.localeCompare(b.fn));
  return { lines, calls: tree.nodes.filter((n) => n.depth > 0).length, maxDepth: tree.depth, functions, hottest };
}

// The plain-words note for a function that repeated calls. Careful wording: saving those calls is only valid when the
// function has no side effects, which a recording cannot prove.
export function repeatNote(f: FunctionCost): string | null {
  if (f.top || f.repeats < 1) return null;
  return `${f.fn} was called ${f.calls} times with only ${f.distinct} different argument${f.distinct === 1 ? '' : 's'}: ` +
    `${f.repeats} call${f.repeats === 1 ? '' : 's'} repeated work already done. If ${f.fn} has no side effects, ` +
    'remembering its results (memoization) would avoid them.';
}
