import { flushSync } from "react-dom";

const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

/**
 * Changes the page with a transition. Things with the same view-transition-name before and after,
 * such as Core and the title of a goal, glide to their new place, and the rest fades. The change
 * itself is never delayed, and a new one skips to the end of the last.
 */
export function change(update: () => void): void {
  const safe = !(window as { __MYRIAD_NO_TRANSITIONS__?: boolean }).__MYRIAD_NO_TRANSITIONS__;
  if (!safe || !document.startViewTransition || calm.matches || document.hidden) {
    update();
    return;
  }
  const transition = document.startViewTransition(() => flushSync(update));
  // It is rejected when another change comes first. The page is right either way.
  transition.ready.catch(() => undefined);
  transition.finished.catch(() => undefined);
}
