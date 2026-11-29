import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

// UI step 2: an ⓘ button that keeps an explanation out of the way until the reader asks for it.
// Click (or Enter / Space) toggles it; Escape or a click elsewhere closes it.
// The note opens to the right of its button, but is moved left as far as needed to stay on screen: a button near
// the right edge of a phone would otherwise push the page sideways.
const EDGE = 8;
export function Info({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  const [open, setOpen] = useState(false), [shift, setShift] = useState(0), box = useRef<HTMLSpanElement>(null), pop = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc); };
  }, [open]);
  // Measured before paint, so the note never shows in the overflowing spot first. Re-measured when the window resizes.
  useLayoutEffect(() => {
    if (!open) { setShift(0); return; }
    const place = () => {
      if (!box.current || !pop.current) return;
      const left = box.current.getBoundingClientRect().left, width = pop.current.offsetWidth, view = document.documentElement.clientWidth;
      setShift(Math.max(EDGE - left, Math.min(0, view - EDGE - (left + width))));
    };
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [open]);
  return <span className="info" ref={box}>
    <button type="button" className="info-button" aria-label={label} aria-expanded={open} title={label} data-testid={testId} onClick={() => setOpen(!open)}>i</button>
    {open && <span className="info-pop" role="note" ref={pop} style={shift ? { left: shift } : undefined}>{children}</span>}
  </span>;
}
