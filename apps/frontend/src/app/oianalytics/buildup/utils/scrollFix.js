/* Smooth scrolling helpers for the build-up page's inner scroll boxes.
 *
 * The page itself scrolls inside <main>, and the heat-map / spike rail are
 * scroll boxes nested inside it. Browsers "latch" a wheel gesture to the inner
 * box, so once the cursor sits on the grid the page stops reacting until the
 * pointer is moved away. These helpers:
 *   - hand the gesture back to the page the moment the inner box has nothing
 *     left to scroll in that direction (no dead zone, no pointer shuffling),
 *   - turn Shift + wheel into a horizontal pan,
 *   - allow click-and-drag panning for left/right movement (useful with a
 *     plain mouse, which has no horizontal wheel),
 *   - mark the box while it scrolls so hover effects and cell animations can
 *     be paused, which keeps the frame rate steady.
 * Display only: no data, calculation or request behaviour is touched.
 */

const SCROLLABLE = /(auto|scroll|overlay)/;

const stepPx = (e, el) => (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? el.clientHeight : 1);

const canY = (el) => el.scrollHeight - el.clientHeight > 1;
const canX = (el) => el.scrollWidth - el.clientWidth > 1;

/** Nearest ancestor that can actually scroll vertically (the page's <main>). */
function pageScroller(el) {
  let p = el.parentElement;
  while (p && p !== document.documentElement) {
    if (p.scrollHeight - p.clientHeight > 1 && SCROLLABLE.test(getComputedStyle(p).overflowY)) return p;
    p = p.parentElement;
  }
  return null;
}

/* Wheel notches arrive as one big delta (~100px+). Applying it straight to a
 * scroll position makes the grid jump, which is unreadable while you are
 * trying to follow a strike across the row. So a notch is added to a target
 * and eased towards over a few frames, at a calmer step than the raw delta. */
const SPEED = 0.55; // how far one notch travels
const EASE = 0.22; // how quickly it settles

function makeGlider() {
  let node = null;
  let axis = 'scrollTop';
  let target = 0;
  let raf = 0;

  const step = () => {
    raf = 0;
    if (!node) return;
    const cur = node[axis];
    const diff = target - cur;
    if (Math.abs(diff) < 0.6) {
      node[axis] = target;
      node = null;
      return;
    }
    node[axis] = cur + diff * EASE;
    if (node[axis] === cur) node[axis] = cur + Math.sign(diff); // sub-pixel floor
    raf = requestAnimationFrame(step);
  };

  return {
    push(n, a, delta) {
      const max = a === 'scrollTop' ? n.scrollHeight - n.clientHeight : n.scrollWidth - n.clientWidth;
      if (n !== node || a !== axis) {
        node = n;
        axis = a;
        target = n[a];
      }
      target = Math.max(0, Math.min(max, target + delta * SPEED));
      if (!raf) raf = requestAnimationFrame(step);
      return target !== n[a];
    },
    stop() {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      node = null;
    },
  };
}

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
  const glide = makeGlider();
  let quietTimer = null;

  const markActive = () => {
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

  const onWheel = (e) => {
    if (e.ctrlKey) return; // leave browser zoom alone
    const unit = stepPx(e, el);
    const dx = e.deltaX * unit;
    const dy = e.deltaY * unit;

    // Shift + wheel: pan sideways inside the box.
    if (e.shiftKey && dy !== 0 && Math.abs(dy) > Math.abs(dx) && canX(el)) {
      e.preventDefault();
      glide.push(el, 'scrollLeft', dy);
      markActive();
      return;
    }

    const vertical = Math.abs(dy) >= Math.abs(dx);
    if (!vertical) {
      if (canX(el)) markActive();
      return; // sideways gesture stays in the box (overscroll-behavior-x stops back-swipe)
    }

    const atTop = el.scrollTop <= 0;
    const atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 1;
    const stuck = !canY(el) || (dy < 0 && atTop) || (dy > 0 && atEnd);

    if (!stuck) {
      // Inside the box: ease the notch instead of letting it jump a whole screen.
      e.preventDefault();
      glide.push(el, 'scrollTop', dy);
      markActive();
      return;
    }

    // Nothing left to scroll here - move the page instead of stalling.
    const page = pageScroller(el);
    e.preventDefault();
    if (page) glide.push(page, 'scrollTop', dy);
    else window.scrollBy(0, dy * SPEED);
  };

  const onScroll = () => markActive();

  el.addEventListener('wheel', onWheel, { passive: false });
  el.addEventListener('scroll', onScroll, { passive: true });

  // ---- click-and-drag panning -------------------------------------------
  let from = null;
  let moved = false;

  const onDown = (e) => {
    if (!drag || e.button !== 0 || e.pointerType === 'touch') return;
    if (e.target.closest('button,a,input,select,textarea,[role="button"]')) return;
    glide.stop();
    from = { x: e.clientX, y: e.clientY, l: el.scrollLeft, t: el.scrollTop };
    moved = false;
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
    glide.stop();
    clearTimeout(quietTimer);
    el.classList.remove('scrolling', 'panning');
    el.removeEventListener('wheel', onWheel);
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
