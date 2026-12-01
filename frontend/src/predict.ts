// Visualization plan D3: prediction mode. Before the learner reveals the next snapshot, ask a small
// multiple-choice question about it. Questions come from the recording alone, and are deterministic
// (the same recording and step always give the same question), so a class or a study sees the same thing.
//   - "What will x be?" when the next step changes a plain value in the current frame;
//   - otherwise "Which line runs next?".
// Distractors are other values the same variable takes in this run, or nearby lines that run at some point.
import type { TraceEvent, Value } from './types';
import { show } from './changes';

export interface Question { kind: 'value' | 'line'; prompt: string; options: string[]; answer: string; step: number }

const isPlain = (v: Value | undefined): v is Value & { kind: 'scalar' } => !!v && v.kind === 'scalar';
const key = (v: Value) => JSON.stringify(v);

// Rotate the options by a step-derived amount so the answer is not always first, but stays reproducible.
function arrange(answer: string, distractors: string[], step: number): string[] {
  const all = [answer, ...distractors.filter((d) => d !== answer)].slice(0, 4);
  const k = (step * 7 + 3) % all.length;
  return [...all.slice(k), ...all.slice(0, k)];
}

export function makeQuestion(events: readonly TraceEvent[], i: number, lines: string[], nullWord = 'None'): Question | null {
  const cur = events[i], next = events[i + 1];
  if (!cur || !next) return null;
  const f = cur.frames[cur.frames.length - 1], g = next.frames[next.frames.length - 1];
  // Value question: same frame on both sides, one plain variable changes or appears.
  if (f && g && f.function === g.function && f.depth === g.depth && cur.frames.length === next.frames.length) {
    const changed = Object.entries(g.locals).find(([n, v]) => isPlain(v) && key(v) !== key(f.locals[n] ?? { kind: 'opaque', type: '' }));
    if (changed) {
      const [name, value] = changed, answer = show(value, nullWord, 30);
      const seen: string[] = [];
      const old = f.locals[name];
      if (isPlain(old)) seen.push(show(old, nullWord, 30));
      if (value.kind === 'scalar' && typeof value.value === 'number') seen.push(String(value.value + 1), String(value.value - 1));
      for (const e of events) {
        const fr = e.frames.find((x) => x.function === g.function), v = fr?.locals[name];
        if (isPlain(v)) { const s = show(v, nullWord, 30); if (!seen.includes(s)) seen.push(s); }
        if (seen.length > 12) break;
      }
      const distractors = [...new Set(seen)].filter((s) => s !== answer).slice(0, 3);
      if (distractors.length) return { kind: 'value', step: i, answer, prompt: `After line ${cur.line} runs, what will ${name} be?`, options: arrange(answer, distractors, i) };
    }
  }
  // Line question: which line is next, among nearby lines this run executes.
  if (next.line <= 0) return null;
  const ran = [...new Set(events.map((e) => e.line).filter((l) => l > 0 && l !== next.line))].sort((a, b) => Math.abs(a - next.line) - Math.abs(b - next.line) || a - b);
  const label = (l: number) => `Line ${l}: ${(lines[l - 1] ?? '').trim().slice(0, 48)}`;
  const distractors = ran.slice(0, 3).map(label);
  if (!distractors.length) return null;
  return { kind: 'line', step: i, answer: label(next.line),
    prompt: cur.event === 'return' ? 'This function is returning. Which line runs next?' : `Line ${cur.line} is about to run. Which line comes after it?`,
    options: arrange(label(next.line), distractors, i) };
}
