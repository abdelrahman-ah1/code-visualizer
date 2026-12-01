import type { usePlayback } from '../usePlayback';
import { nextStop, prevStop } from '../breakpoints';
import { stepBackOver, stepOut, stepOver } from '../stepping';
import type { TraceEvent } from '../types';
import { useMemo } from 'react';
import { timelineMarks } from '../timelinemarks';
export function Controls({ playback: p, count, stops = [], events = [] }: { playback: ReturnType<typeof usePlayback>; count: number; stops?: readonly number[]; events?: readonly TraceEvent[] }) {
  // Visualization plan D1: step over a call, back over one, or out of the current function, as in a debugger.
  const over = stepOver(events, p.index), back = stepBackOver(events, p.index), out = stepOut(events, p.index);
  const go = (i: number | undefined) => { if (i !== undefined) p.seek(i); };
  const marks = useMemo(() => timelineMarks(events), [events]);
  return <section className="controls" aria-label="Playback controls"><div className="control-buttons">
    <button onClick={() => p.seek(0)} disabled={!count || p.index === 0}>First</button>
    <button onClick={() => p.seek(p.index - 1)} disabled={!count || p.index === 0}>Previous</button>
    <button className="primary" onClick={p.toggle} disabled={count < 2}>{p.playing ? 'Pause' : p.index === count - 1 && count > 1 ? 'Replay' : 'Play'}</button>
    <button onClick={() => p.seek(p.index + 1)} disabled={!count || p.index === count - 1}>Next</button>
    <button onClick={() => p.seek(count - 1)} disabled={!count || p.index === count - 1}>Last</button>
    {events.length > 0 && <span className="step-group" role="group" aria-label="Debugger stepping">
      <button onClick={() => go(back)} disabled={back === undefined} title="Go back to the previous step in this function, skipping the insides of calls">Back over</button>
      <button onClick={() => go(over)} disabled={over === undefined} title="Run to the next step in this function: a call on this line is skipped as a whole">Step over</button>
      <button onClick={() => go(out)} disabled={out === undefined} title="Run until this function has returned to its caller">Step out</button>
    </span>}
    <button onClick={p.prevBreak} disabled={prevStop(stops, p.index) === undefined} aria-label="Previous breakpoint" title="Jump to the previous recorded stop on a breakpoint line">◂ Break</button>
    <button onClick={p.nextBreak} disabled={nextStop(stops, p.index) === undefined} aria-label="Next breakpoint" title="Jump to the next recorded stop on a breakpoint line">Break ▸</button>
  </div><div className="timeline"><label htmlFor="step">{count ? `Step ${p.index + 1} of ${count}` : 'No steps'}</label>
    <input id="step" aria-label="Step timeline" aria-valuetext={count ? `Step ${p.index + 1} of ${count}` : undefined} type="range" min="0" max={Math.max(0, count - 1)} value={p.index} disabled={count < 2} onChange={(e) => p.seek(Number(e.target.value))}/>
    {marks.length > 0 && count > 1 && <div className="timeline-marks" data-testid="timeline-marks">{marks.map((m) => <button type="button" key={m.index}
      className={`tl-mark ${m.kind}`} tabIndex={-1} data-kind={m.kind} style={{ left: `${(m.index / (count - 1)) * 100}%` }} title={`Step ${m.index + 1}: ${m.label}`}
      aria-label={`Jump to step ${m.index + 1}: ${m.label}`} onClick={() => p.seek(m.index)}/>)}</div>}</div>
    <label className="speed">Speed<select aria-label="Playback speed" value={p.speed} onChange={(e) => p.setSpeed(Number(e.target.value))}>
      {[0.5, 1, 2, 4, 8].map((speed) => <option value={speed} key={speed}>{speed} steps/s</option>)}</select></label>
  </section>;
}
