// UI step 1: keyboard shortcuts for the replay. A pure mapping from a key event to an action, so it can be
// unit tested; Replay.tsx attaches it to the window. Keys are ignored while the reader types in a field, uses
// the timeline slider, or has tabbed into the diagram / source to scroll them (those use the arrow keys), and with Ctrl/Alt/Cmd.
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
const TYPING = 'input, textarea, select, [contenteditable=""], [contenteditable="true"]';
// The diagram and the source scroll with the arrow keys, and the details tabs move with them, but only when the reader
// moved focus there with the keyboard. After a click on them (or on a line number inside the source) the arrow keys
// keep stepping the replay. ? and Escape always work.
const PANNING = '.structure-scroll, .source, [role=tab]';
const NAVIGATION = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', ' '];
const POINTER_FOCUS = 'data-pointer-focus';

// Marks such an area that received focus from a click, so shortcutFor can tell it from one reached with Tab.
// :focus-visible cannot be used for this: Chromium starts matching it at the first key press after a click.
// Returns a cleanup function.
export function trackFocusSource(win: Window): () => void {
  let pointer = false;
  const down = () => { pointer = true; }, key = () => { pointer = false; };
  const focus = (e: FocusEvent) => { if (e.target instanceof Element && e.target.matches(PANNING)) e.target.toggleAttribute(POINTER_FOCUS, pointer); };
  win.addEventListener('pointerdown', down, true); win.addEventListener('keydown', key, true); win.addEventListener('focusin', focus, true);
  return () => { win.removeEventListener('pointerdown', down, true); win.removeEventListener('keydown', key, true); win.removeEventListener('focusin', focus, true); };
}

export function shortcutFor(e: KeyLike): ShortcutAction | null {
  if (e.ctrlKey || e.altKey || e.metaKey) return null;
  const el = typeof Element !== 'undefined' && e.target instanceof Element ? e.target : null;
  if (el?.closest(TYPING)) return null;
  if (el?.matches(PANNING) && !el.hasAttribute(POINTER_FOCUS) && NAVIGATION.includes(e.key)) return null;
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
