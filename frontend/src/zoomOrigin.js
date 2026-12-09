// Zoom a modal in from (and back out to) the element that opened it, so
// it's easy to see which spot card a modal belongs to.
import { cubicOut } from "svelte/easing";

let lastOrigin = null;

/** Remember the element a modal is being opened from (e.g. a spot card). */
export function setZoomOrigin(el) {
  lastOrigin = el || null;
}

/** Take the remembered origin (cleared so a stale one isn't reused). */
export function takeZoomOrigin() {
  const el = lastOrigin;
  lastOrigin = null;
  return el;
}

function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/** Usable origin: still in the page and at least partly on screen. */
function originRect(origin) {
  if (!origin?.isConnected) return null;
  const r = origin.getBoundingClientRect();
  if (r.width === 0 || r.height === 0) return null;
  if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) return null;
  return r;
}

/**
 * Svelte transition: the node grows out of `origin` on intro and shrinks
 * back into it on outro. Falls back to a fade when there's no usable
 * origin (scrolled away, spot expired) or the user prefers reduced motion.
 */
export function zoomFrom(node, { origin = null, duration = 260 } = {}) {
  const from = prefersReducedMotion() ? null : originRect(origin);
  if (!from) {
    return { duration: 150, css: t => `opacity: ${t}` };
  }
  const to = node.getBoundingClientRect();
  const dx = from.left + from.width / 2 - (to.left + to.width / 2);
  const dy = from.top + from.height / 2 - (to.top + to.height / 2);
  const sx = from.width / to.width;
  const sy = from.height / to.height;
  return {
    duration,
    easing: cubicOut, // Svelte plays it in reverse (t 1 -> 0) when closing
    css: (t, u) =>
      `transform-origin: center center;` +
      `transform: translate(${dx * u}px, ${dy * u}px) scale(${sx + (1 - sx) * t}, ${sy + (1 - sy) * t});` +
      `opacity: ${0.25 + 0.75 * t};`,
  };
}

/** Briefly pulse an element so the eye lands on it after a modal closes. */
export function flashOrigin(el) {
  if (!el?.isConnected || prefersReducedMotion()) return;
  el.classList.remove("zoom-origin-flash");
  void el.offsetWidth; // restart the animation if it's already running
  el.classList.add("zoom-origin-flash");
  el.addEventListener("animationend", () => el.classList.remove("zoom-origin-flash"), { once: true });
}
