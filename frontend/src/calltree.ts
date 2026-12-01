// The recursion tree: every function call in a recording as a node, with its arguments and what it returned.
// Pure functions of the recorded events, no React and no DOM, so each rule can be unit tested.
//
// How calls are found: a `call` event opens an activation one frame deeper than the stack before it; an activation
// closes at its `return` event, or as soon as the stack is shallower than it (C++ one-line functions have no return
// event, and an exception can unwind several frames at once). C++ adds a `<globals>` pseudo-frame, which is not a call.
//
// Layout is computed once for the whole run, then a step only decides which nodes are shown and highlighted, so a
// node never moves while you step (the same rule as the structure diagram). Leaves take consecutive slots left to
// right in call order; a parent sits centred over its first and last child.
import type { TraceEvent, Value } from './types';
import { show } from './changes';

export interface CallNode {
  id: number;
  parent: number | null;
  depth: number;               // 0 for the program itself (<module> or main)
  fn: string;
  args: [string, Value][];     // the parameters as recorded at the call
  start: number;               // event index of the call
  end?: number;                // event index where it returned or was unwound; undefined while still running at the end
  returnValue?: Value;         // when a return event recorded one
  raised?: string;             // the exception it was unwound by, when one escaped it
  children: number[];
  key: string;                 // function plus argument values: equal keys are the same call made again
  repeatOf?: number;           // the first node with the same key, when this call repeats it
  before?: boolean;            // already running when the recording began (start_line): its arguments were not recorded
  x: number;                   // slot (leaf columns) for the layout
}

export interface CallTree {
  nodes: CallNode[];
  topAt: number[];             // per event: the innermost activation on the stack at that step (-1 before the first call)
  slots: number;               // number of leaf columns
  depth: number;               // deepest level (root = 0)
}

const PSEUDO = new Set(['<globals>']);
const userFrames = (e: TraceEvent) => e.frames.filter((f) => !PSEUDO.has(f.function));

// Parameters only: Python records just the parameters at a call; C++ records every local of the function, so locals
// that have no value yet ("uninitialised ...") are left out.
function callArgs(e: TraceEvent): [string, Value][] {
  const frame = userFrames(e).at(-1);
  if (!frame) return [];
  return Object.entries(frame.locals).filter(([, v]) => !(v.kind === 'opaque' && v.type.startsWith('uninitialised ')));
}

const keyOf = (fn: string, args: [string, Value][]) =>
  `${fn}(${args.map(([k, v]) => `${k}=${v.kind === 'scalar' ? JSON.stringify(v.value) : v.kind === 'ref' ? `#${v.id}` : v.kind}`).join(',')})`;

export function buildCallTree(events: readonly TraceEvent[]): CallTree {
  const nodes: CallNode[] = [], stack: number[] = [], topAt: number[] = [], firstOf = new Map<string, number>();
  const pending = new Map<number, string>();   // an exception seen in an activation and not (yet) caught there
  const open = (e: TraceEvent, i: number, depth: number) => {
    const frames = userFrames(e), frame = frames[depth], innermost = depth === frames.length - 1;
    // Only a call event records a call's arguments. A frame met at any other event was already running (a recording
    // that starts partway); its locals by then are not its arguments, so none are shown and it is no one's repeat.
    const before = depth > 0 && !(innermost && e.event === 'call');
    const args = depth > 0 && !before ? callArgs(e) : [], key = keyOf(frame.function, args);
    const node: CallNode = { id: nodes.length, parent: stack.length ? stack[stack.length - 1] : null, depth, fn: frame.function,
      args, start: i, children: [], key, x: 0, ...(before ? { before } : {}) };
    if (depth > 0 && !before) { const first = firstOf.get(key); if (first === undefined) firstOf.set(key, node.id); else node.repeatOf = first; }
    if (node.parent !== null) nodes[node.parent].children.push(node.id);
    nodes.push(node); stack.push(node.id);
  };
  const close = (i: number) => {
    const id = stack.pop()!, node = nodes[id];
    node.end ??= i;
    const raised = pending.get(id);
    if (raised !== undefined && node.returnValue === undefined) node.raised = raised;
  };
  events.forEach((e, i) => {
    const depth = userFrames(e).length;
    // A call adds one frame, so everything at or below its depth from before has finished.
    const keep = e.event === 'call' ? depth - 1 : depth;
    while (stack.length > Math.max(0, keep)) close(i);
    if (e.event === 'call' || stack.length < depth) {
      while (stack.length < depth) open(e, i, stack.length);   // the first event of a recording may start inside a frame
    }
    const top = stack.length ? stack[stack.length - 1] : -1;
    if (top >= 0) {
      if (e.event === 'exception' && e.exception_type) pending.set(top, e.exception_type);
      else if (e.event === 'line') pending.delete(top);       // a later line in the same call: it was caught there
      else if (e.event === 'return') {
        const node = nodes[top];
        node.end = i;
        if (e.return_value && !pending.has(top)) node.returnValue = e.return_value;
      }
    }
    topAt.push(top);
  });
  for (const id of stack) if (pending.has(id) && nodes[id].end !== undefined) nodes[id].raised = pending.get(id);
  // Layout over the whole run.
  let next = 0, deepest = 0;
  const place = (id: number) => {
    const n = nodes[id]; deepest = Math.max(deepest, n.depth);
    if (!n.children.length) { n.x = next++; return; }
    n.children.forEach(place);
    n.x = (nodes[n.children[0]].x + nodes[n.children[n.children.length - 1]].x) / 2;
  };
  nodes.filter((n) => n.parent === null).forEach((n) => place(n.id));
  return { nodes, topAt, slots: Math.max(1, next), depth: deepest };
}

// The activations on the stack at a step, outermost first.
export function activePath(tree: CallTree, index: number): number[] {
  const path: number[] = [];
  for (let id = tree.topAt[index] ?? -1; id >= 0; id = tree.nodes[id].parent ?? -1) path.unshift(id);
  return path;
}

export type CallState = 'future' | 'active' | 'current' | 'done';
export function stateAt(tree: CallTree, id: number, index: number, path: readonly number[]): CallState {
  const n = tree.nodes[id];
  if (n.start > index) return 'future';
  if (path.length && path[path.length - 1] === id) return 'current';
  if (path.includes(id)) return 'active';
  return 'done';
}

// "fib(n=3)": the function and its arguments as recorded at the call. The program itself is "program" (Python) or
// "main()" (C++). Simple view names an object argument by its type ("a Node") instead of a run-local ID.
export function callLabel(n: CallNode, events: readonly TraceEvent[], nullWord = 'None', simple = false, max = 14): string {
  if (n.depth === 0) return n.fn === '<module>' ? 'program' : `${n.fn}()`;
  if (n.before) return `${n.fn}(…)`;
  const arg = (v: Value) => {
    if (simple && v.kind === 'ref') { const t = events[n.start]?.heap[v.id]?.type; return t ? `a ${t}` : 'an object'; }
    return show(v, nullWord, max);
  };
  return `${n.fn}(${n.args.map(([k, v]) => `${k}=${arg(v)}`).join(', ')})`;
}

// What the call gave back, as far as the recording shows at this step. A call still open when an incomplete
// recording ends (a crash, a limit) "did not finish"; one with no recorded value (a C++ void or one-line function)
// just "returned".
export function resultLabel(n: CallNode, index: number, lastIndex: number, complete: boolean, nullWord = 'None'): string {
  if (n.start > index) return '';
  if (n.end === undefined || n.end > index) return n.end === undefined && index === lastIndex && !complete ? 'did not finish' : 'running';
  if (n.raised) return `raised ${n.raised}`;
  if (n.depth === 0 && n.fn === '<module>') return 'finished';    // a Python program "returns" None: not worth showing
  if (n.returnValue) return `→ ${show(n.returnValue, nullWord, 12)}`;
  return 'returned';
}
