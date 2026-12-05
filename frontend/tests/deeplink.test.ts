import { describe, expect, it } from 'vitest';
import { wantedExample } from '../src/deeplink';

describe('wantedExample', () => {
  it('reads a bundled recording from the query', () => {
    expect(wantedExample('?example=05_alias')).toBe('05_alias');
    expect(wantedExample('?from=learn&example=cpp_06_use_after_free')).toBe('cpp_06_use_after_free');
  });
  it('ignores a name the viewer does not ship', () => {
    expect(wantedExample('?example=99_missing')).toBeNull();
    expect(wantedExample('?example=')).toBeNull();
    expect(wantedExample('')).toBeNull();
    expect(wantedExample('?other=05_alias')).toBeNull();
  });
});
