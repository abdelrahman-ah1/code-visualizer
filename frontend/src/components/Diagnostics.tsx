import { memo } from 'react';
import type { Diagnostic } from '../types';

// M5: what the compiler, the memory checker and the run itself found. Text only, never HTML.
// Each finding is a card: its kind and where it came from, the message, and, when the source is at hand, the lines it
// names (made, freed, used) quoted from the program. "Go to the step" appears only when the recording has a step on
// that line (a compile error has no steps at all).
const label: Record<Diagnostic['severity'], string> = { error: 'Error', warning: 'Warning', info: 'Note' };
const sourceName: Record<string, string> = {
  compiler: 'Compiler', sanitizer: 'Memory check (whole run, at exit)', runtime: 'Run', scanner: 'Unsupported feature', tracer: 'Recorder', toolchain: 'Setup',
};

const count = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

function Icon({ severity }: { severity: Diagnostic['severity'] }) {
  return <svg className="diag-icon" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
    {severity === 'warning' ? <><path d="M8 2l6.5 11.5h-13z" strokeLinejoin="round"/><path d="M8 6.5v3.5M8 12v.3" strokeLinecap="round"/></>
      : <><circle cx="8" cy="8" r="6.5"/><path d={severity === 'error' ? 'M8 4.5v4M8 11v.5' : 'M8 7.5v4M8 5v.3'} strokeLinecap="round"/></>}
  </svg>;
}

interface Props { items: Diagnostic[]; lines?: readonly string[]; stepAtLine?: (line: number) => number | undefined; onSeek?: (index: number) => void }

export const Diagnostics = memo(function Diagnostics({ items, lines, stepAtLine, onSeek }: Props) {
  if (!items.length) return null;
  return <section className="panel diagnostics" aria-label="Diagnostics" data-testid="diagnostics">
    <h2>Findings <small>{count(items.filter((d) => d.severity === 'error').length, 'error')} · {count(items.filter((d) => d.severity === 'warning').length, 'warning')}</small></h2>
    <ul>{items.map((d, i) => {
      // The lines this finding names, in program order, each with what happened there.
      const marks: [number | undefined, string][] = [[d.allocated_line, 'made'], [d.freed_line, 'freed'],
        [d.line, d.kind === 'memory-leak' ? 'made' : d.freed_line ? 'used after free' : 'here']];
      const named = marks.filter((x): x is [number, string] => typeof x[0] === 'number' && !!lines?.[x[0] - 1]?.trim())
        .filter((x, k, all) => all.findIndex((y) => y[0] === x[0]) === k).sort((a, b) => a[0] - b[0]);
      const step = d.line !== undefined && stepAtLine ? stepAtLine(d.line) : undefined;
      return <li key={i} className={`diag ${d.severity}`} data-kind={d.kind}>
        <div className="diag-head"><b><Icon severity={d.severity}/>{label[d.severity]}</b> <span className="diag-source">{sourceName[d.source] ?? d.source}</span>
          {d.line !== undefined && <span className="diag-line">{d.kind === 'memory-leak' ? 'allocated at line' : 'line'} {d.line}{d.column !== undefined ? `:${d.column}` : ''}</span>}</div>
        <p>{d.message}</p>
        {named.length > 1 && <ol className="diag-lines" aria-label="The lines involved">{named.map(([n, what]) => <li key={n} className={`diag-at ${what.replaceAll(' ', '-')}`}>
          <span className="diag-n">{n}</span><code>{lines![n - 1].trim()}</code><span className="diag-what">{what}</span></li>)}</ol>}
        {step !== undefined && onSeek && <button type="button" className="diag-go" onClick={() => onSeek(step)}>Go to the step on line {d.line}</button>}
      </li>;
    })}</ul>
    {items.some((d) => d.source === 'sanitizer') && <p className="hint" data-testid="twice-note">Your program is run twice: once for the step-by-step recording and
      once more, separately, for the memory check. Each run has its own working folder, but files written with absolute paths and network calls can still
      happen twice. Only the recording's output is shown.</p>}
    <p className="hint">Memory-check findings come from a separate native run of the whole program. They explain problems; they are not a guarantee that nothing else is wrong.</p>
  </section>;
});
