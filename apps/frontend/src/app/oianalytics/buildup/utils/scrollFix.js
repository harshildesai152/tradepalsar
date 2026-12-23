/* Scroll helpers for the build-up page's inner scroll boxes (grid, spike rail).
 *
 * Deliberately does NOT touch the wheel. The browser's own wheel scrolling is
 * already smooth and matches the device in use (mouse, free-spin wheel,
 * trackpad, touch); re-driving the scroll position from JS makes it feel fast
 * and jerky instead, and native scrolling chains to the page by itself once
 * the box reaches its limit.
 *
 * What stays here is only what the browser does not do on its own:
 *   - click-and-drag panning, so the grid moves left/right with a plain mouse
 *     that has no horizontal wheel,
 *   - a "scrolling" class while the box moves, so hover effects and cell
 *     animations pause and the hover tooltip hides.
 * Display only: no data, calculation or request behaviour is touched.
 */

const canY = (el) => el.scrollHeight - el.clientHeight > 1;
const canX = (el) => el.scrollWidth - el.clientWidth > 1;

/**
 * @param {HTMLElement} el   the scroll box
 * @param {object}  [opts]
 * @param {Function} [opts.onQuiet] called when scrolling settles
 * @param {Function} [opts.onActive] called when scrolling starts (hide tooltips)
 * @param {boolean} [opts.drag]  enable click-and-drag panning (default true)
 * @returns {Function} cleanup
 */
export function attachScrollFix(el, opts = {}) {
  if (!el) return () => {};
  const { onActive, onQuiet, drag = true } = opts;
  let quietTimer = null;

  const onScroll = () => {
    if (!el.classList.contains('scrolling')) {
      el.classList.add('scrolling');
      if (onActive) onActive();
    }
    clearTimeout(quietTimer);
    quietTimer = setTimeout(() => {
      el.classList.remove('scrolling');
      if (onQuiet) onQuiet();
    }, 140);
  };

  el.addEventListener('scroll', onScroll, { passive: true });

  // ---- click-and-drag panning -------------------------------------------
  let from = null;
  let moved = false;

  const onDown = (e) => {
    moved = false; // a drag that ended outside the box must not swallow this click
    if (!drag || e.button !== 0 || e.pointerType === 'touch') return;
    if (e.target.closest('button,a,input,select,textarea,[role="button"]')) return;
    from = { x: e.clientX, y: e.clientY, l: el.scrollLeft, t: el.scrollTop };
  };

  const onMove = (e) => {
    if (!from) return;
    const dx = e.clientX - from.x;
    const dy = e.clientY - from.y;
    if (!moved) {
      if (Math.abs(dx) + Math.abs(dy) < 6) return;
      moved = true;
      el.classList.add('panning');
      if (onActive) onActive();
    }
    if (canX(el)) el.scrollLeft = from.l - dx;
    if (canY(el)) el.scrollTop = from.t - dy;
    e.preventDefault();
  };

  const onUp = () => {
    if (!from) return;
    from = null;
    el.classList.remove('panning');
  };

  // A drag must not fire the cell click it ended on.
  const onClickCapture = (e) => {
    if (moved) {
      e.stopPropagation();
      e.preventDefault();
      moved = false;
    }
  };

  if (drag) {
    el.addEventListener('pointerdown', onDown);
    window.addEventListener('pointermove', onMove, { passive: false });
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    el.addEventListener('click', onClickCapture, true);
  }

  return () => {
    clearTimeout(quietTimer);
    el.classList.remove('scrolling', 'panning');
    el.removeEventListener('scroll', onScroll);
    if (drag) {
      el.removeEventListener('pointerdown', onDown);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      el.removeEventListener('click', onClickCapture, true);
    }
  };
}

export default attachScrollFix;
