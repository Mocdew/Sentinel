/*
 * Pulse design system — theme switching (framework-agnostic, no deps).
 * Typed port of the design system's theme.js; behaviour is unchanged.
 *
 * - Default preference is "dark" when nothing is stored.
 * - Where the browser supports the View Transitions API, switching the theme
 *   reveals the new theme in a circle expanding from the clicked control.
 * - Reduced motion and unsupported browsers fall back to an instant swap.
 *
 * The anti-flash snippet lives in index.html <head>, before the stylesheet.
 */

export type ThemePref = "light" | "dark" | "system";

const KEY = "ds-theme";
const EVENT = "ds-theme-change";

export function readThemePref(): ThemePref {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark" || v === "system") return v;
  } catch {}
  return "dark";
}

export function resolveTheme(pref: ThemePref): "light" | "dark" {
  return pref === "system" ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : pref;
}

/** Save + apply a theme preference. `origin` is the point the reveal expands from (e.g. the click). */
export function setThemePref(pref: ThemePref, origin?: { x: number; y: number }) {
  try {
    localStorage.setItem(KEY, pref);
  } catch {}
  const next = resolveTheme(pref);
  const root = document.documentElement;

  const apply = () => {
    root.dataset.theme = next;
    window.dispatchEvent(new CustomEvent(EVENT, { detail: pref }));
  };

  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (root.dataset.theme === next || reduce || !document.startViewTransition) {
    apply();
    return;
  }

  const x = origin?.x ?? innerWidth / 2;
  const y = origin?.y ?? 0;
  const r = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  const t = document.startViewTransition(apply);
  t.ready
    .then(() =>
      root.animate(
        { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${r}px at ${x}px ${y}px)`] },
        { duration: 650, easing: "cubic-bezier(0.22, 1, 0.36, 1)", pseudoElement: "::view-transition-new(root)" },
      ),
    )
    .catch(() => {});
}

/** Subscribe to preference changes from any control. Returns an unsubscribe fn. */
export function onThemeChange(cb: (pref: ThemePref) => void) {
  const h = (e: Event) => cb((e as CustomEvent<ThemePref>).detail);
  window.addEventListener(EVENT, h);
  return () => window.removeEventListener(EVENT, h);
}
