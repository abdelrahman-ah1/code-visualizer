// A small drawing of each example card's idea (first screen). Pure decoration (aria-hidden): the card's title and text
// say the same in words. Colours come from the theme: ink for objects, accent for references, signal for the part
// the example is about, line for the quiet rest.
import type { JSX } from 'react';
const ART: Record<string, JSX.Element> = {
  '05_alias': <>
    <rect className="art-ink" x="52" y="10" width="34" height="24" rx="5"/>
    <path className="art-ref" d="M4 8h12c14 0 18 10 34 12M4 36h12c14 0 18-10 34-12"/>
    <circle className="art-ref-fill" cx="4" cy="8" r="2.5"/><circle className="art-ref-fill" cx="4" cy="36" r="2.5"/>
  </>,
  '17_fibonacci_tree': <>
    <path className="art-dim" d="M41 9L27 19M47 9l14 10M22 26l-8 9M26 26l8 9"/>
    <circle className="art-ink" cx="44" cy="6" r="4"/><circle className="art-ink" cx="24" cy="22" r="4"/><circle className="art-sig dashed" cx="64" cy="22" r="4"/>
    <circle className="art-ink" cx="12" cy="38" r="4"/><circle className="art-sig dashed" cx="36" cy="38" r="4"/>
  </>,
  '12_linked_list_insert': <>
    <rect className="art-ink" x="2" y="6" width="18" height="14" rx="3"/><rect className="art-ink" x="34" y="6" width="18" height="14" rx="3"/>
    <rect className="art-ink" x="68" y="6" width="18" height="14" rx="3"/><rect className="art-sig" x="51" y="26" width="18" height="14" rx="3"/>
    <path className="art-ref" d="M20 13h12M52 13h14"/><path className="art-sig" d="M44 20c0 10 2 13 6 13M69 33c6 0 8-4 8-11"/>
  </>,
  '18_binary_search': <>
    <path className="art-dim thick" d="M4 30h80"/><path className="art-sig thick" d="M45 30h20"/>
    <path className="art-ref" d="M45 18v6M65 18v6"/><path className="art-sig" d="M55 8v8"/>
  </>,
  '19_quicksort': <>
    <path className="art-ink thick" d="M6 40V22M16 40V10M26 40V30M36 40V16"/><path className="art-ref thick" d="M52 40V30M62 40V22M72 40V16M82 40V10"/>
    <path className="art-sig dashed" d="M44 4v38"/>
  </>,
  '20_grid_bfs': <>
    <rect className="art-sig-fill" x="2" y="2" width="12" height="12" rx="2"/><rect className="art-ref-fill strong" x="16" y="2" width="12" height="12" rx="2"/>
    <rect className="art-dim" x="30" y="2" width="12" height="12" rx="2"/><rect className="art-ref-fill strong" x="2" y="16" width="12" height="12" rx="2"/>
    <rect className="art-ref-fill" x="16" y="16" width="12" height="12" rx="2"/><rect className="art-dim" x="30" y="16" width="12" height="12" rx="2"/>
    <rect className="art-ref-fill" x="2" y="30" width="12" height="12" rx="2"/><rect className="art-dim" x="16" y="30" width="12" height="12" rx="2"/>
    <rect className="art-ink" x="30" y="30" width="12" height="12" rx="2"/>
  </>,
  '21_hash_table': <>
    <rect className="art-ink" x="2" y="4" width="16" height="10" rx="2"/><rect className="art-ink" x="2" y="17" width="16" height="10" rx="2"/>
    <rect className="art-ink" x="2" y="30" width="16" height="10" rx="2"/><path className="art-ref" d="M18 9h6M18 22h6M18 35h6"/>
    <rect className="art-dim-fill" x="26" y="5" width="10" height="8" rx="2"/><rect className="art-dim-fill" x="40" y="5" width="10" height="8" rx="2"/>
    <rect className="art-dim-fill" x="26" y="18" width="10" height="8" rx="2"/><rect className="art-dim-fill" x="40" y="18" width="10" height="8" rx="2"/>
    <rect className="art-sig-fill" x="54" y="18" width="10" height="8" rx="2"/><rect className="art-dim-fill" x="26" y="31" width="10" height="8" rx="2"/>
  </>,
  cpp_04_binary_tree_insert: <>
    <rect className="art-ink" x="34" y="2" width="20" height="12" rx="3"/><rect className="art-ink" x="10" y="28" width="20" height="12" rx="3"/>
    <rect className="art-sig" x="58" y="28" width="20" height="12" rx="3"/><path className="art-ref" d="M38 14L24 27M50 14l14 13"/>
  </>,
  cpp_06_use_after_free: <>
    <rect className="art-bad dashed" x="50" y="10" width="34" height="24" rx="5"/><path className="art-ref" d="M4 22h40M43 17l6 5-6 5"/>
    <path className="art-bad" d="M60 17l14 10M74 17L60 27"/><circle className="art-ref-fill" cx="4" cy="22" r="2.5"/>
  </>,
};

export function ExampleArt({ file }: { file: string }) {
  const art = ART[file];
  if (!art) return null;
  return <svg className="example-art" width="88" height="44" viewBox="0 0 88 44" aria-hidden="true" focusable="false">{art}</svg>;
}
