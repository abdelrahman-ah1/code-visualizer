// Visualization plan D2: marks under the timeline for the moments a learner looks for:
// a function call, a return to the caller, an exception. Long recordings are bucketed so the strip
// never draws more than `max` marks; within a bucket the most important kind wins.
import type { TraceEvent } from './types';

export type MarkKind = 'call' | 'return' | 'exception';
export interface TimelineMark { index: number; kind: MarkKind; label: string }
const RANK: Record<MarkKind, number> = { exception: 3, call: 2, return: 1 };

export function timelineMarks(events: readonly TraceEvent[], max = 300): TimelineMark[] {
  const raw: TimelineMark[] = [];
  events.forEach((e, i) => {
    const fn = e.frames[e.frames.length - 1]?.function ?? '';
    if (e.event === 'exception') raw.push({ index: i, kind: 'exception', label: `${e.exception_type ?? 'Exception'} on line ${e.line}` });
    else if (e.event === 'call' && i > 0 && fn !== '<module>') raw.push({ index: i, kind: 'call', label: `call ${fn}` });
    else if (e.event === 'return' && fn !== '<module>' && fn !== '<globals>') raw.push({ index: i, kind: 'return', label: `${fn} returns` });
  });
  if (raw.length <= max || events.length < 2) return raw;
  const size = events.length / max, best = new Map<number, TimelineMark>();
  for (const m of raw) {
    const b = Math.floor(m.index / size), cur = best.get(b);
    if (!cur || RANK[m.kind] > RANK[cur.kind]) best.set(b, m);
  }
  return [...best.values()].sort((a, b) => a.index - b.index);
}
