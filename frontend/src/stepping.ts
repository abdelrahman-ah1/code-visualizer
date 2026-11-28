// Visualization plan D1: debugger-style stepping over saved snapshots.
// The stack depth of a snapshot is its number of frames. Nothing is re-run; these only pick an event index.
import type { TraceEvent } from './types';

const depth = (e: TraceEvent | undefined) => e?.frames.length ?? 0;

// Step over: the next snapshot that is not inside a call made from here, i.e. at the same depth or shallower.
// A line that calls a function is skipped as a whole; a line that returns lands in the caller.
export function stepOver(events: readonly TraceEvent[], i: number): number | undefined {
  const d = depth(events[i]);
  for (let j = i + 1; j < events.length; j++) if (depth(events[j]) <= d && events[j].event !== 'call') return j;
  return events.length > i + 1 ? events.length - 1 : undefined;
}

// Step back over: the previous snapshot at the same depth or shallower, skipping the insides of calls.
export function stepBackOver(events: readonly TraceEvent[], i: number): number | undefined {
  const d = depth(events[i]);
  for (let j = i - 1; j >= 0; j--) if (depth(events[j]) <= d && events[j].event !== 'return') return j;
  return i > 0 ? 0 : undefined;
}

// Step out: the first snapshot back in the caller, after the current function has returned.
// At the outermost level there is no caller, so it goes to the end of the recording.
export function stepOut(events: readonly TraceEvent[], i: number): number | undefined {
  const d = depth(events[i]);
  for (let j = i + 1; j < events.length; j++) if (depth(events[j]) < d) return j;
  return events.length > i + 1 ? events.length - 1 : undefined;
}
