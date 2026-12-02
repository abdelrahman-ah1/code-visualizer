// "What changed": compares two consecutive snapshots and describes, in plain words, what the
// step between them did. Pure function of the two events, so it works for every recording,
// old or new, Python or C++, with no tracer change.
//
// Timing: event n is recorded BEFORE its line runs, so the difference between event n-1 and
// event n is the effect of running event n-1's line (or of entering / leaving a frame).
import type { Frame, HeapNode, TraceEvent, Value } from './types';

export type ChangeKind = 'call' | 'return' | 'exception' | 'new-var' | 'set-var' | 'del-var' | 'new-obj' | 'gone-obj' | 'freed' | 'leak' | 'mutate' | 'output';
export interface Change { kind: ChangeKind; text: string; ids?: string[] }
export interface StepSummary { ranLine?: number; headline: string; changes: Change[] }

const same = (a: Value | undefined, b: Value | undefined) => JSON.stringify(a) === JSON.stringify(b);

// A short, learner-friendly rendering of one value. Strings keep their quotes so 5 and "5" differ.
export function show(v: Value | undefined, nullWord = 'None', max = 24): string {
  if (!v) return '?';
  let s: string;
  switch (v.kind) {
    case 'ref': return v.cell !== undefined ? `${v.id}[${v.cell}]` : v.id;
    case 'opaque': return v.type.startsWith('uninitialised ') ? 'uninitialised' : `${v.type} (opaque)`;
    case 'truncated': return `${v.type} (omitted)`;
    case 'scalar':
      if (v.value === null) return nullWord;
      s = typeof v.value === 'string' ? JSON.stringify(v.value) : typeof v.value === 'boolean' && nullWord === 'None' ? (v.value ? 'True' : 'False') : String(v.value);
  }
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

// Variable names that lead to one object in a snapshot: the current frame first, then the callers, then one
// hop through a field or a cell ("head.next", "grid[1]"). Used by the simple view instead of run-local IDs.
export function namesFor(event: TraceEvent, id: string, exclude?: string, directOnly = false): string[] {
  const out: string[] = [];
  const add = (n: string) => { if (n !== exclude && !out.includes(n)) out.push(n); };
  const frames = [...event.frames].reverse();
  for (const f of frames) for (const [n, v] of Object.entries(f.locals)) if (v.kind === 'ref' && v.id === id) add(n);
  if (out.length || directOnly) return out;
  for (const f of frames) for (const [n, v] of Object.entries(f.locals)) {
    if (v.kind !== 'ref') continue;
    const h = event.heap[v.id];
    for (const [k, w] of Object.entries(h?.fields ?? {})) if (w.kind === 'ref' && w.id === id) add(`${n}.${k}`);
    (h?.items ?? []).forEach((w, i) => { if (w.kind === 'ref' && w.id === id) add(`${n}[${i}]`); });
  }
  return out;
}

// How objects are named in the sentences. Full detail names them by ID ("list o1"); the simple view by the
// variables that reach them ("list a", "the Node new refers to"), falling back to "a Node" when none does.
interface Namer {
  nullWord: string;
  val(v: Value | undefined, at: TraceEvent, max?: number, exclude?: string, directOnly?: boolean): string;   // a value as it appears in a sentence
  obj(id: string, at: TraceEvent): string;                                                  // "list o1" / "list a"
  owner(id: string, at: TraceEvent): string;                                                // the left of "x.next": "o2" / "prev"
}
const typeOf = (at: TraceEvent, id: string) => at.heap[id]?.type ?? 'object';
const article = (t: string) => (/^[aeiou]/i.test(t) ? 'an' : 'a');
const join = (names: string[]) => names.slice(0, 2).join(' / ');
function fullNamer(nullWord: string): Namer {
  return {
    nullWord,
    val: (v, _at, max = 24) => show(v, nullWord, max),
    obj: (id, at) => (at.heap[id] ? `${at.heap[id].type} ${id}` : id),
    owner: (id) => id,
  };
}
function simpleNamer(nullWord: string): Namer {
  return {
    nullWord,
    val: (v, at, max = 24, exclude, directOnly = false) => {
      if (v?.kind !== 'ref') return show(v, nullWord, max);
      const n = namesFor(at, v.id, exclude, directOnly), t = typeOf(at, v.id);
      return n.length ? join(n) : `${article(t)} ${t}`;
    },
    obj: (id, at) => { const n = namesFor(at, id), t = typeOf(at, id); return n.length ? `${t} ${join(n)}` : `${article(t)} ${t}`; },
    owner: (id, at) => { const n = namesFor(at, id); return n.length ? n[0] : `the ${typeOf(at, id)}`; },
  };
}

function describeVar(name: string, before: Value | undefined, after: Value | undefined, N: Namer, prev: TraceEvent, cur: TraceEvent, where: string, simple: boolean): Change | null {
  if (same(before, after)) return null;
  // Where a reference now leads. Simple view: "the same list as a" when another name already reaches it,
  // otherwise "a new list" / "a list"; full detail: "list o1".
  const target = (id: string) => {
    if (!simple) return N.obj(id, cur);
    const others = namesFor(cur, id, name), t = typeOf(cur, id);
    return others.length ? `the same ${t} as ${join(others)}` : `${prev.heap[id] ? article(t) : 'a new'} ${t}`;
  };
  const was = (v: Value) => (v.kind === 'ref' ? N.val(v, prev, 24, name) : N.val(v, prev));
  // A pointer into an array (C++ int* p = &a[3]) points at one cell of it, not at the whole array.
  const refWords = (v: Extract<Value, { kind: 'ref' }>) => (v.cell !== undefined ? `points to cell ${v.cell} of ${target(v.id)}` : `refers to ${target(v.id)}`);
  if (before === undefined && after) {
    if (after.kind === 'opaque' && /^(function|class|type|builtin_function_or_method|module)$/.test(after.type))
      return { kind: 'new-var', text: `Defined ${after.type === 'type' ? 'class' : after.type === 'module' ? 'module' : 'function'} ${name}${where}` };
    const ids = after.kind === 'ref' ? [after.id] : undefined;
    return { kind: 'new-var', ids, text: after.kind === 'ref' ? `${name}${where} now ${refWords(after)}` : `${name}${where} = ${N.val(after, cur)}` };
  }
  if (before && after === undefined) return { kind: 'del-var', text: `${name}${where} no longer exists` };
  if (before && after) {
    if (after.kind === 'ref') return { kind: 'set-var', ids: [after.id], text: `${name}${where} now ${refWords(after)} (was ${was(before)})` };
    return { kind: 'set-var', text: `${name}${where}: ${was(before)} → ${N.val(after, cur)}` };
  }
  return null;
}

// Changes inside one object that exists in both snapshots: list/array cells, dict entries, object fields.
function describeObject(id: string, a: HeapNode, b: HeapNode, N: Namer, prev: TraceEvent, cur: TraceEvent, out: Change[], simple: boolean) {
  const name = N.obj(id, cur), own = N.owner(id, cur);
  const to = (v: Value, field: string) => (simple ? N.val(v, cur, 24, field, true) : v.kind === 'ref' ? N.obj(v.id, cur) : N.val(v, cur));
  if (a.items && b.items) {
    const n = Math.min(a.items.length, b.items.length), cells: string[] = [];
    for (let i = 0; i < n; i++) if (!same(a.items[i], b.items[i])) cells.push(`[${i}]: ${N.val(a.items[i], prev, 12)} → ${N.val(b.items[i], cur, 12)}`);
    const la = a.length ?? a.items.length, lb = b.length ?? b.items.length;
    if (lb > la) {
      const added = b.items.slice(a.items.length).map((v) => N.val(v, cur, 12));
      out.push({ kind: 'mutate', ids: [id], text: `${name} grew from ${la} to ${lb} item${lb === 1 ? '' : 's'}${added.length && added.length <= 4 ? ` (added ${added.join(', ')})` : ''}` });
    } else if (lb < la) out.push({ kind: 'mutate', ids: [id], text: `${name} shrank from ${la} to ${lb} item${lb === 1 ? '' : 's'}` });
    // A shift (insert or remove at the front) changes every cell; the length line already says it.
    if (cells.length && (lb === la || cells.length <= 3)) out.push({ kind: 'mutate', ids: [id], text: `${name}${cells.length > 4 ? `: ${cells.length} cells changed` : ` ${cells.join(', ')}`}` });
  }
  if (a.entries && b.entries) {
    const key = (v: Value) => JSON.stringify(v);
    const before = new Map(a.entries.map(([k, v]) => [key(k), v])), after = new Map(b.entries.map(([k, v]) => [key(k), v]));
    const parts: string[] = [];
    for (const [k, v] of b.entries) {
      const old = before.get(key(k));
      if (old === undefined) parts.push(`added ${N.val(k, cur, 12)}: ${N.val(v, cur, 12)}`);
      else if (!same(old, v)) parts.push(`${N.val(k, cur, 12)}: ${N.val(old, prev, 12)} → ${N.val(v, cur, 12)}`);
    }
    for (const [k] of a.entries) if (!after.has(key(k))) parts.push(`removed ${N.val(k, cur, 12)}`);
    if (parts.length) out.push({ kind: 'mutate', ids: [id], text: `${name}${parts.length > 4 ? `: ${parts.length} entries changed` : ` ${parts.join(', ')}`}` });
  }
  if (a.fields && b.fields) {
    for (const [f, v] of Object.entries(b.fields)) {
      const old = a.fields[f];
      if (old === undefined) {
        out.push({ kind: 'mutate', ids: v.kind === 'ref' ? [id, v.id] : [id],
          text: v.kind === 'ref' ? `${own}.${f} now points to ${to(v, `${own}.${f}`)}` : `${own}.${f} = ${N.val(v, cur)}` });
        continue;
      }
      if (!same(old, v)) {
        const ids = v.kind === 'ref' ? [id, v.id] : [id];
        out.push({ kind: 'mutate', ids, text: v.kind === 'ref'
          ? `${own}.${f} now points to ${to(v, `${own}.${f}`)} (was ${N.val(old, prev, 24, `${own}.${f}`, true)})`
          : `${own}.${f}: ${N.val(old, prev)} → ${N.val(v, cur)}` });
      }
    }
  }
  if (b.freed && !a.freed) out.push({ kind: 'freed', ids: [id], text: `${name} was freed (delete). Pointers to it are now dangling` });
  if (b.orphan && !a.orphan && !b.freed) out.push({ kind: 'leak', ids: [id], text: `${name} became unreachable without being freed (a leak)` });
}

// Two frame lists share a prefix while the same calls are still active.
function commonFrames(a: Frame[], b: Frame[]) {
  let i = 0;
  while (i < a.length && i < b.length && a[i].depth === b[i].depth && a[i].function === b[i].function) i++;
  return i;
}

const callText = (f: Frame, N: Namer, cur: TraceEvent, prev: TraceEvent, simple: boolean) => `${f.function}(${Object.entries(f.locals).slice(0, 4)
  .map(([k, v]) => `${k}=${simple && v.kind === 'ref' && !prev.heap[v.id] && !namesFor(cur, v.id, k).length ? `a new ${typeOf(cur, v.id)}` : N.val(v, cur, 14, k)}`)
  .join(', ')}${Object.keys(f.locals).length > 4 ? ', …' : ''})`;

// `lines` (the source split into lines) is optional; with it a class body is named as such instead of as a call.
// `simple`: name objects by the variables that reach them instead of by run-local IDs (the simple view).
export function describeStep(prev: TraceEvent | undefined, cur: TraceEvent, nullWord = 'None', lines?: string[], simple = false): StepSummary {
  if (!prev) return { headline: 'Start of the recording. Nothing has run yet.', changes: [] };
  const N = simple ? simpleNamer(nullWord) : fullNamer(nullWord);
  const changes: Change[] = [];
  // Same function at the same depth is not proof of the same call: a return followed by a new call of
  // the same function (nested constructors, a loop of calls) must read as finished + called.
  let shared = commonFrames(prev.frames, cur.frames);
  if (prev.event === 'return') shared = Math.min(shared, prev.frames.length - 1);
  if (cur.event === 'call') shared = Math.min(shared, cur.frames.length - 1);
  const isClassBody = (f: Frame, line: number | undefined) => !!line && !!lines && new RegExp(`^\\s*class\\s+${f.function.replace(/[^\w]/g, '')}\\b`).test(lines[line - 1] ?? '');
  const ranLine = prev.line > 0 ? prev.line : undefined;
  let headline = ranLine ? `Line ${ranLine} ran.` : 'The program started.';
  const top = prev.frames[prev.frames.length - 1];
  const leftFn = prev.event === 'return' && prev.frames.length > shared && !isClassBody(top, prev.frames[prev.frames.length - 2]?.line) ? prev.frames[prev.frames.length - 1].function : undefined;
  if (leftFn && leftFn !== '<module>') headline = `${leftFn} finished.`;

  // Frames left (returned or unwound), deepest first.
  for (let i = prev.frames.length - 1; i >= shared; i--) {
    const f = prev.frames[i];
    if (f.function === '<module>' || f.function === '<globals>') continue;
    const rv = i === prev.frames.length - 1 && prev.event === 'return' && f.function !== '__init__' ? prev.return_value : undefined;
    if (isClassBody(f, prev.frames[i - 1]?.line)) continue;   // "Defined class X" follows from the variable change
    changes.push({ kind: 'return', text: rv && !cur.exception_type ? `${f.function} finished and returned ${N.val(rv, prev)}` : `${f.function} finished` });
  }
  // Frames entered.
  for (let i = shared; i < cur.frames.length; i++) {
    const f = cur.frames[i];
    if (f.function === '<module>' || f.function === '<globals>') continue;
    if (isClassBody(f, cur.frames[i - 1]?.line)) { changes.push({ kind: 'call', text: `Running the body of class ${f.function}` }); continue; }
    changes.push({ kind: 'call', text: `Called ${callText(f, N, cur, prev, simple)}` });
    if (i === cur.frames.length - 1) headline = leftFn && leftFn !== '<module>' ? `${leftFn} finished, then ${f.function} was called.`
      : ranLine ? `Line ${ranLine} called ${f.function}.` : `Called ${f.function}.`;
  }
  // Variables in frames that stayed.
  for (let i = 0; i < shared; i++) {
    const a = prev.frames[i], b = cur.frames[i];
    const where = shared > 1 && i !== shared - 1 ? ` (in ${b.function})` : '';
    const names = new Set([...Object.keys(a.locals), ...Object.keys(b.locals)]);
    for (const n of names) { const c = describeVar(n, a.locals[n], b.locals[n], N, prev, cur, where, simple); if (c) changes.push(c); }
  }
  // Objects: created, changed, gone.
  for (const [id, node] of Object.entries(cur.heap)) {
    const old = prev.heap[id];
    if (!old) changes.push({ kind: 'new-obj', ids: [id], text: `Created ${simple
      ? `${article(node.type)} ${node.type}${namesFor(cur, id).length ? ` (${join(namesFor(cur, id))})` : ''}`
      : N.obj(id, cur)}${node.length !== undefined ? ` with ${node.length} item${node.length === 1 ? '' : 's'}` : ''}` });
    else describeObject(id, old, node, N, prev, cur, changes, simple);
  }
  const gone = Object.keys(prev.heap).filter((id) => !cur.heap[id]);
  if (gone.length) changes.push({ kind: 'gone-obj', ids: gone, text: `No longer reachable: ${gone.slice(0, 5).map((id) => (simple
    ? (namesFor(prev, id).length ? `the ${typeOf(prev, id)} ${join(namesFor(prev, id))} referred to` : `${article(typeOf(prev, id))} ${typeOf(prev, id)}`)
    : N.obj(id, prev))).join(', ')}${gone.length > 5 ? ` and ${gone.length - 5} more` : ''}` });

  if (cur.stdout.length > prev.stdout.length && cur.stdout.startsWith(prev.stdout)) {
    const text = cur.stdout.slice(prev.stdout.length).replace(/\n$/, '');
    changes.push({ kind: 'output', text: `Printed: ${text.length > 60 ? `${text.slice(0, 59)}…` : text}` });
  }
  if (cur.event === 'exception' && cur.exception_type) {
    changes.push({ kind: 'exception', text: `${cur.exception_type} raised. It may still be caught` });
    headline = `${ranLine ? `Line ${ranLine}` : 'This step'} raised ${cur.exception_type}.`;
  }
  if (cur.event === 'return' && !changes.some((c) => c.kind === 'call')) headline = `${ranLine ? `Line ${ranLine} ran. ` : ''}${cur.frames[cur.frames.length - 1]?.function
    ?? 'The frame'} is returning${cur.return_value && cur.frames[cur.frames.length - 1]?.function !== '__init__' ? ` ${N.val(cur.return_value, cur)}` : ''}.`;
  if (!changes.length && ranLine) headline = `Line ${ranLine} ran. Nothing visible changed.`;
  return { ranLine, headline, changes };
}
