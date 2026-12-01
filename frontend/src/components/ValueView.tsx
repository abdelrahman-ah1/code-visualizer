import { createContext, useContext } from 'react';
import type { Value } from '../types';
import { show } from '../changes';

// What the replay tells every ValueView: the language's word for a null value ("None" or "null", which also picks
// True/False or true/false), and how to open a referenced object in the Heap tab. Without onRef a reference is a plain
// in-page link, which only works while the Heap tab is on screen.
export interface ValueSettings { nullWord: string; onRef?: (id: string) => void }
export const ValueContext = createContext<ValueSettings>({ nullWord: 'None' });

export function ValueView({ value }: { value: Value }) {
  const { nullWord, onRef } = useContext(ValueContext);
  if (value.kind === 'ref') return <a className="ref" href={`#heap-${encodeURIComponent(value.id)}`}
    onClick={onRef ? (e) => { e.preventDefault(); onRef(value.id); } : undefined}>→ {value.id}</a>;
  if (value.kind === 'opaque' && value.type.startsWith('uninitialised '))
    return <span className="warning" title="This variable exists but its declaration has not stored a value yet">{value.type}</span>;
  if (value.kind === 'opaque') return <span className="muted">{value.type} (opaque)</span>;
  if (value.kind === 'truncated') return <span className="warning">{value.type}: omitted</span>;
  return <span className="scalar">{show(value, nullWord, Infinity)}{value.truncated && <b className="warning"> [truncated]</b>}</span>;
}
