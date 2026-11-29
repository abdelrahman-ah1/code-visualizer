import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

// UI step 2: an ⓘ button that keeps an explanation out of the way until the reader asks for it.
// Click (or Enter / Space) toggles it; Escape or a click elsewhere closes it.
export function Info({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  const [open, setOpen] = useState(false), box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc); };
  }, [open]);
  return <span className="info" ref={box}>
    <button type="button" className="info-button" aria-label={label} aria-expanded={open} title={label} data-testid={testId} onClick={() => setOpen(!open)}>i</button>
    {open && <span className="info-pop" role="note">{children}</span>}
  </span>;
}
