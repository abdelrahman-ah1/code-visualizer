// The RunSight brand: the lockup that heads the page and the tab icon, one file each for the dark and the light theme.
//
// Both are data URLs from brandAssets.ts, so nothing is fetched: an exported session file loads nothing at all, and a
// file on disk has no assets beside it. The theme effect below keeps the tab icon and the browser's own bar on the
// theme the page is showing, because the reader can pick a theme the system does not share.
import { ICON_DARK, ICON_LIGHT, LOGO_DARK, LOGO_LIGHT } from './brandAssets';

export const LOGO = { light: LOGO_LIGHT, dark: LOGO_DARK } as const;
export const ICON = { light: ICON_LIGHT, dark: ICON_DARK } as const;
// The page background of each theme, for the browser's own bar (the same colours as --bg in style.css).
export const BAR = { light: '#f6f7f9', dark: '#0d0f12' } as const;

// Point the tab icon and the browser bar at the theme the app is showing. Called on every theme change, so a pick
// that differs from the system setting still gets the matching icon.
export function applyThemeChrome(dark: boolean): void {
  const mode = dark ? 'dark' : 'light';
  const links = Array.from(document.querySelectorAll<HTMLLinkElement>('link[rel="icon"]'));
  let icon = links[0];
  if (!icon) {
    icon = document.createElement('link');
    icon.rel = 'icon';
    document.head.append(icon);
  }
  for (const extra of links.slice(1)) extra.remove();
  icon.type = 'image/png';
  icon.removeAttribute('media');
  icon.href = ICON[mode];
  const bars = Array.from(document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]'));
  for (const extra of bars.slice(1)) extra.remove();
  if (bars[0]) { bars[0].removeAttribute('media'); bars[0].content = BAR[mode]; }
}
