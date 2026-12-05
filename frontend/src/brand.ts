// The RunSight brand: the lockup that heads the page and the tab icon, one file each for the dark and the light theme.
//
// The lockup is inlined (a data: URL) because an exported session file loads nothing: its Content-Security-Policy
// allows data: images only, and a file on disk has no assets beside it. Both are small, quantised PNGs (about 5 KB).
// public/brand/ holds the same mark for the static <link> tags in index.html, which give the tab its icon before any
// JavaScript runs; the theme effect below then takes the icon over, because the reader can pick a theme the system
// does not share.
import logoLight from './assets/brand/runsight-logo.png?inline';
import logoDark from './assets/brand/runsight-logo-dark.png?inline';
import iconLight from './assets/brand/runsight-icon-32.png?inline';
import iconDark from './assets/brand/runsight-icon-dark-32.png?inline';

export const LOGO = { light: logoLight, dark: logoDark } as const;
export const ICON = { light: iconLight, dark: iconDark } as const;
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
