import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

// UI step 2: an ⓘ button that keeps an explanation out of the way until the reader asks for it.
// Click (or Enter / Space) toggles it; Escape or a click elsewhere closes it.
// The note opens to the right of its button, but is moved left as far as needed to stay on screen: a button near
// the right edge of a phone would otherwise push the page sideways.
const EDGE = 8, WIDTH = 320;   // WIDTH matches .info-pop { width: min(320px, calc(100vw - 16px)) }
// How far left the note must move to stay on screen, from the button's position alone: the note is placed before it is
// ever drawn. Measuring it after a first layout at its unshifted spot is not enough: WebKit keeps that spot's overflow,
// so the page could still scroll sideways although the note had moved.
function shiftFor(button: HTMLElement): number {
  const left = button.getBoundingClientRect().left, view = document.documentElement.clientWidth, width = Math.min(WIDTH, view - 2 * EDGE);
  return Math.max(EDGE - left, Math.min(0, view - EDGE - (left + width)));
}
export function Info({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  const [open, setOpen] = useState(false), [shift, setShift] = useState(0), box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc); };
  }, [open]);
  // Placed again when the window resizes while the note is open.
  useEffect(() => {
    if (!open) return;
    const place = () => { if (box.current) setShift(shiftFor(box.current)); };
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [open]);
  const toggle = () => { if (!open && box.current) setShift(shiftFor(box.current)); setOpen(!open); };
  return <span className="info" ref={box}>
    <button type="button" className="info-button" aria-label={label} aria-expanded={open} title={label} data-testid={testId} onClick={toggle}>i</button>
    {open && <span className="info-pop" role="note" style={shift ? { left: shift } : undefined}>{children}</span>}
  </span>;
}
