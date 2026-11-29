import { describe, expect, it } from 'vitest';
import { shortcutFor } from '../src/shortcuts';
const k = (key: string, o: Partial<{ shiftKey: boolean; ctrlKey: boolean; altKey: boolean; metaKey: boolean }> = {}) =>
  shortcutFor({ key, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, target: null, ...o });
describe('keyboard shortcuts (UI step 1)', () => {
  it('arrows step, Shift+arrows step over and out', () => {
    expect(k('ArrowRight')).toBe('next');
    expect(k('ArrowLeft')).toBe('prev');
    expect(k('ArrowRight', { shiftKey: true })).toBe('over');
    expect(k('ArrowLeft', { shiftKey: true })).toBe('backOver');
    expect(k('ArrowUp', { shiftKey: true })).toBe('out');
    expect(k('ArrowUp')).toBeNull();
  });
  it('Home, End, Space, ? and Escape', () => {
    expect(k('Home')).toBe('first');
    expect(k('End')).toBe('last');
    expect(k(' ')).toBe('play');
    expect(k('?', { shiftKey: true })).toBe('help');
    expect(k('Escape')).toBe('closeHelp');
  });
  it('leaves browser and OS shortcuts alone', () => {
    expect(k('ArrowRight', { ctrlKey: true })).toBeNull();
    expect(k('ArrowLeft', { altKey: true })).toBeNull();
    expect(k('End', { metaKey: true })).toBeNull();
    expect(k('a')).toBeNull();
  });
});
