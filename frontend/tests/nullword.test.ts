import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { parseTrace } from '../src/parseTrace';
import { buildScenes, fmt, laneSummary } from '../src/structures';
import { describe as describeValue, parseWatch, resolveWatch } from '../src/watch';
import { nullWordOf } from '../src/replay';
import type { Value } from '../src/types';
// Each language's own words for null and booleans, in the diagram, its screen-reader summaries and the Watch panel.
const load = (name: string) => parseTrace(readFileSync(new URL(`../public/examples/${name}.trace.json`, import.meta.url), 'utf8'));
const scalar = (value: null | boolean): Value => ({ kind: 'scalar', type: value === null ? 'NoneType' : 'bool', value });

describe('null and boolean words', () => {
  it('picks the word from the recording runtime', () => {
    expect(nullWordOf(load('05_alias'))).toBe('None');
    expect(nullWordOf(load('cpp_01_linked_list_swap'))).toBe('null');
  });
  it('fmt: None/True/False by default, null/true/false for C++', () => {
    expect([fmt(scalar(null)), fmt(scalar(true)), fmt(scalar(false))]).toEqual(['None', 'True', 'False']);
    expect([fmt(scalar(null), 9, 'null'), fmt(scalar(true), 9, 'null'), fmt(scalar(false), 9, 'null')]).toEqual(['null', 'true', 'false']);
  });
  it('a C++ list summary ends in null, a Python one in None', () => {
    const summaries = (name: string) => {
      const t = load(name), s = buildScenes(t), w = nullWordOf(t);
      return t.events.flatMap((e, i) => s[i].lanes.map((l) => laneSummary(l, e, s[i], w)));
    };
    const cpp = summaries('cpp_01_linked_list_swap').filter((x) => x.includes(' list '));
    expect(cpp.some((x) => x.endsWith('→ null'))).toBe(true);
    expect(cpp.some((x) => x.includes('None'))).toBe(false);
    expect(summaries('11_linked_list_build').some((x) => x.endsWith('→ None'))).toBe(true);
  });
  it('Watch describes a C++ null pointer as null', () => {
    const t = load('cpp_01_linked_list_swap'), w = nullWordOf(t), parsed = parseWatch('head');
    if (!parsed.ok) throw new Error(parsed.error);
    const texts = t.events.map((e) => resolveWatch(e, parsed.path)).filter((r) => r.ok).map((r) => (r.ok ? describeValue(t.events[0], r.value, 2, new Set(), w) : ''));
    expect(texts.length).toBeGreaterThan(0);
    expect(texts.join(' ')).not.toContain('None');
    expect(describeValue(t.events[0], scalar(null), 2, new Set(), w)).toBe('null');
    expect(describeValue(t.events[0], scalar(true), 2, new Set(), w)).toBe('true');
    expect(describeValue(t.events[0], scalar(null))).toBe('None');
  });
});
