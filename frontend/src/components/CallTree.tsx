// The recursion tree (calltree.ts): every call as a box with its arguments and result, laid out once for the whole run.
// While you step, the tree grows: calls not made yet are hidden (or faint with "Whole run"), the calls on the stack are
// highlighted, the current one most. A dashed box is a call made again with the same arguments: repeated work.
// Clicking a box jumps to the step where that call started.
import { useEffect, useMemo, useRef, useState } from 'react';
import type { TraceEvent } from '../types';
import type { CallTree as Tree } from '../calltree';
import { activePath, callLabel, resultLabel, stateAt } from '../calltree';
import { Info } from './Info';

const SLOT = 118, BOX_W = 108, BOX_H = 38, LEVEL = 56, PAD = 10;
const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

interface Props { tree: Tree; events: readonly TraceEvent[]; complete: boolean; index: number; simple?: boolean; nullWord?: string; onSeek: (i: number) => void }
export function CallTree({ tree, events, complete, index, simple = false, nullWord = 'None', onSeek }: Props) {
  const [whole, setWhole] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const path = useMemo(() => activePath(tree, index), [tree, index]);
  const current = path.length ? path[path.length - 1] : -1;
  const last = events.length - 1;
  const calls = tree.nodes.length - 1, repeats = tree.nodes.filter((n) => n.repeatOf !== undefined).length;
  const x = (slot: number) => PAD + slot * SLOT, y = (depth: number) => PAD + depth * LEVEL;
  // Keep the current call in view as you step (only the diagram scrolls, never the page).
  useEffect(() => {
    const el = box.current, n = tree.nodes[current];
    if (!el || !n) return;
    const cx = x(n.x) + BOX_W / 2, cy = y(n.depth) + BOX_H / 2;
    if (cx < el.scrollLeft + 40 || cx > el.scrollLeft + el.clientWidth - 40) el.scrollLeft = cx - el.clientWidth / 2;
    if (cy < el.scrollTop + 30 || cy > el.scrollTop + el.clientHeight - 30) el.scrollTop = cy - el.clientHeight / 2;
  }, [current, tree]);
  if (calls < 1) return <section className="panel"><h2>Call tree</h2><p className="hint" data-testid="calltree-empty">This recording calls no functions.</p></section>;
  const width = x(tree.slots - 1) + BOX_W + PAD, height = y(tree.depth) + BOX_H + PAD;
  const shown = tree.nodes.filter((n) => whole || n.start <= index);
  return <section className="panel calltree" aria-label="Call tree">
    <div className="calltree-head">
      <h2>Call tree <small data-testid="calltree-summary">{calls} call{calls === 1 ? '' : 's'} · {tree.depth} level{tree.depth === 1 ? '' : 's'} deep{repeats ? ` · ${repeats} repeated` : ''}</small>
        {' '}<Info label="About the call tree">Every call, with its arguments and what it returned. Highlighted: the calls on the stack
        at this step, the current one strongest. Dashed: the same call made again with the same arguments, which is repeated work.
        Whole run also shows the calls not made yet. Click a call to go to the step where it starts.</Info></h2>
      <div className="calltree-tools">
        <p className="calltree-legend" aria-hidden="true"><span className="lg-now">running now</span><span className="lg-stack">on the stack</span>
          <span className="lg-repeat">same call again</span></p>
        <button type="button" aria-pressed={whole} data-testid="calltree-whole" onClick={() => setWhole(!whole)}>Whole run</button>
      </div>
    </div>
    <div className="calltree-scroll" ref={box}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Call tree with ${calls} calls`} data-testid="calltree-svg">
        {shown.filter((n) => n.parent !== null).map((n) => {
          const p = tree.nodes[n.parent!], state = stateAt(tree, n.id, index, path);
          return <path key={`e${n.id}`} className={`ct-edge ${state}`} d={`M ${x(p.x) + BOX_W / 2} ${y(p.depth) + BOX_H} L ${x(n.x) + BOX_W / 2} ${y(n.depth)}`}/>;
        })}
        {shown.map((n) => {
          const state = stateAt(tree, n.id, index, path), label = callLabel(n, events, nullWord, simple, 10);
          const result = resultLabel(n, index, last, complete, nullWord);
          const again = n.repeatOf !== undefined ? `, the same call as at step ${tree.nodes[n.repeatOf].start + 1}` : '';
          const describe = `${label}${result ? `, ${result}` : ''}${again}. Step ${n.start + 1}.`;
          const go = () => onSeek(n.start);
          return <g key={n.id} className={`ct-node ${state}${n.repeatOf !== undefined ? ' repeat' : ''}`} data-testid={`call-${n.id}`} data-state={state}
            transform={`translate(${x(n.x)} ${y(n.depth)})`} role="button" tabIndex={0} aria-label={describe}
            onClick={go} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } }}>
            <title>{describe}</title>
            <rect width={BOX_W} height={BOX_H} rx={7}/>
            <text className="ct-call" x={BOX_W / 2} y={16} textAnchor="middle">{clip(label, 17)}</text>
            <text className="ct-result" x={BOX_W / 2} y={30} textAnchor="middle" data-testid={`call-${n.id}-result`}>{clip(result, 17)}</text>
          </g>;
        })}
      </svg>
    </div>
    {current >= 0 && <p className="calltree-now" data-testid="calltree-current">Now in: {callLabel(tree.nodes[current], events, nullWord, simple, 24)}</p>}
  </section>;
}
