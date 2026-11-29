// UI step 1: keyboard shortcuts for the replay. A pure mapping from a key event to an action, so it can be
// unit tested; Replay.tsx attaches it to the window. Keys are ignored while the reader types in a field, uses
// the timeline slider, or pans the diagram / source (those already use the arrow keys), and with Ctrl/Alt/Cmd.
export type ShortcutAction = 'next' | 'prev' | 'over' | 'backOver' | 'out' | 'first' | 'last' | 'play' | 'help' | 'closeHelp';

export const SHORTCUTS: { keys: string; action: string }[] = [
  { keys: '→ / ←', action: 'Next / previous step' },
  { keys: 'Shift + → / ←', action: 'Step over / back over a call' },
  { keys: 'Shift + ↑', action: 'Step out of the current function' },
  { keys: 'Home / End', action: 'First / last step' },
  { keys: 'Space', action: 'Play / pause' },
  { keys: '?', action: 'Show or hide this list' },
];

interface KeyLike { key: string; shiftKey: boolean; ctrlKey: boolean; altKey: boolean; metaKey: boolean; target: EventTarget | null }
const OWN_KEYS = 'input, textarea, select, [contenteditable=""], [contenteditable="true"], .structure-scroll, .source';

export function shortcutFor(e: KeyLike): ShortcutAction | null {
  if (e.ctrlKey || e.altKey || e.metaKey) return null;
  const el = typeof Element !== 'undefined' && e.target instanceof Element ? e.target : null;
  if (el?.closest(OWN_KEYS)) return null;
  if (e.key === '?') return 'help';
  if (e.key === 'Escape') return 'closeHelp';
  // Space and Enter on a focused button already press that button.
  if (e.key === ' ' && el?.closest('button, a, [role=tab]')) return null;
  switch (e.key) {
    case 'ArrowRight': return e.shiftKey ? 'over' : 'next';
    case 'ArrowLeft': return e.shiftKey ? 'backOver' : 'prev';
    case 'ArrowUp': return e.shiftKey ? 'out' : null;
    case 'Home': return 'first';
    case 'End': return 'last';
    case ' ': return 'play';
  }
  return null;
}
