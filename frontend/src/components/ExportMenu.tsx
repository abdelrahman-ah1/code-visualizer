import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

// One "Save or share" button instead of three equal ones next to the recording name. It opens a short list: each way to
// save, with a line on what it is for, and the note on what an exported file contains. Escape or a click elsewhere closes
// it; choosing an action closes it too.
export interface ExportAction { label: string; what: string; run: () => void }
export function ExportMenu({ actions, note }: { actions: ExportAction[]; note: ReactNode }) {
  const [open, setOpen] = useState(false), box = useRef<HTMLDivElement>(null), toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); toggle.current?.focus(); } };
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc); };
  }, [open]);
  return <div className="export-menu" ref={box}>
    <button type="button" ref={toggle} className="export-toggle" aria-expanded={open} aria-controls="export-options" data-testid="export-menu"
      onClick={() => setOpen(!open)}>Save or share <span aria-hidden="true">▾</span></button>
    {open && <div className="export-options" id="export-options">
      {actions.map((a) => <div className="export-option" key={a.label}>
        <button type="button" onClick={() => { setOpen(false); a.run(); }}>{a.label}</button><span className="export-what">{a.what}</span></div>)}
      <p className="export-note">{note}</p>
    </div>}
  </div>;
}
