// A content page (for example /learn/python-visualizer) opens one of the bundled recordings with
// /?example=05_alias. The name is checked against the list the viewer ships, so a stale link in a page
// opens the first screen instead of an error.
import { EXAMPLES } from './examples';

export function wantedExample(search: string): string | null {
  const name = new URLSearchParams(search).get('example');
  return name !== null && EXAMPLES.includes(name) ? name : null;
}
