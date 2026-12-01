import { memo, useCallback, useEffect, useMemo, useRef } from 'react';
const NO_NAMES: readonly string[] = [];
import { Info } from './Info';

// Marker per event type: arrow for a line or call, a return arrow, a warning sign for an exception.
const MARK: Record<string, string> = { line: '\u25B6', call: '\u25B6', return: '\u21A9', exception: '\u26A0' };
// One source line. memo() means a playback step re-renders only the two lines whose props
// changed (the one that just stopped being current and the new current one), not the whole file.
// `ran`: this line is the one that just executed (Python Tutor's faint arrow). It is never also the active line.
// `count` (when the Counts view is on): how many times the line ran before this step; `heat` is that count over the
// highest count in the run, drawn as a bar behind the number.
const CodeLine = memo(function CodeLine({ n, text, active, ran, linked, kind, breakpoint, onToggle, count, heat }: {
  n: number; text: string; active: boolean; ran: boolean; linked: boolean; kind: string; breakpoint: boolean; onToggle: (line: number) => void
  count?: number; heat?: number
}) {
  return <div className={`code-line ${active ? 'active' : ''}${ran ? ' ran' : ''}${linked ? ' linked' : ''}`} aria-current={active ? 'step' : undefined} data-ran={ran || undefined}>
    <span className="exec-arrow" aria-hidden="true">{active ? MARK[kind] ?? '\u25B6' : ran ? '\u2192' : ''}</span>
    <button type="button" className={`line-number ${breakpoint ? 'bp-on' : ''}`} aria-pressed={breakpoint} aria-label={`Breakpoint on line ${n}`}
      title={breakpoint ? `Remove breakpoint on line ${n}` : `Set breakpoint on line ${n}`} onClick={() => onToggle(n)}>{n}</button>
    {count !== undefined && <span className="line-count" style={{ ['--heat' as string]: `${Math.round((heat ?? 0) * 100)}%` }}
      title={`Ran ${count} time${count === 1 ? '' : 's'} before this step`} data-testid={`count-${n}`}>{count ? `${count}×` : ''}</span>}
    <code>{text || ' '}</code>
  </div>;
});

export const Source = memo(function Source({ lines, line, ranLine, highlightNames = NO_NAMES, kind, breakpoints, onToggleBreakpoint, counts, maxCount = 0, onToggleCounts }: {
  lines: string[]; line: number | undefined; ranLine?: number; highlightNames?: readonly string[]; kind: string; breakpoints: ReadonlySet<number>;
  onToggleBreakpoint: (line: number) => void
  counts?: ReadonlyMap<number, number> | null; maxCount?: number; onToggleCounts?: () => void
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Scroll only the source viewport, not the whole page on each playback tick.
    const parent = box.current, item = parent?.querySelector<HTMLElement>('[aria-current]');
    if (item && parent && (item.offsetTop < parent.scrollTop || item.offsetTop + item.offsetHeight > parent.scrollTop + parent.clientHeight))
      parent.scrollTop = item.offsetTop - parent.clientHeight / 2;
  }, [line]);
  // UI step 4: lines that mention a hovered variable (whole-word match).
  const linkRe = useMemo(() => (highlightNames.length ? new RegExp(`\\b(${highlightNames.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})\\b`) : null), [highlightNames]);
  const toggle = useCallback((n: number) => onToggleBreakpoint(n), [onToggleBreakpoint]);
  return <section className="panel source-panel"><h2>Source <small><span className="legend-ran">→ just ran</span> · <span className="legend-next">▶ runs next</span></small> <Info
    label="About the source view">Read only. ▶ marks the line about to run, → the line that just ran. Click a line number to set a breakpoint.
    Counts shows how many times each line ran before this step.</Info>
    {onToggleCounts && <button type="button" className="counts-toggle" aria-pressed={!!counts} data-testid="toggle-counts" onClick={onToggleCounts}>Counts</button>}</h2>
    <div className="source" tabIndex={0} aria-label="Recorded source" ref={box}>
    {lines.map((text, i) => <CodeLine key={i} n={i + 1} text={text} active={line === i + 1} ran={ranLine === i + 1 && line !== i + 1}
      linked={!!linkRe && linkRe.test(text)} kind={kind} breakpoint={breakpoints.has(i + 1)} onToggle={toggle}
      count={counts ? counts.get(i + 1) ?? 0 : undefined} heat={counts && maxCount ? (counts.get(i + 1) ?? 0) / maxCount : 0}/>)}
  </div></section>;
});
