// Tilt: an element with data-tilt leans toward the pointer (at most 8 degrees)
// and settles back when the pointer leaves.
const TILT_MAX = 8;

// Angles in degrees for a pointer at (x, y) over a box {left, top, width, height}.
// The side nearest the pointer swings toward it, so the card "faces" the pointer.
function tiltAngles(x, y, box, max = TILT_MAX) {
  const clamp = (n) => Math.min(1, Math.max(-1, n));
  const px = clamp(((x - box.left) / box.width) * 2 - 1);  // -1 left edge, 1 right edge
  const py = clamp(((y - box.top) / box.height) * 2 - 1);  // -1 top edge, 1 bottom edge
  return { rx: -py * max, ry: px * max };
}

(function () {
  if (typeof document === "undefined") return; // running under node (the tests)
  // No tilt for people who asked for less motion, or on touch screens (no hover).
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (window.matchMedia("(hover: none)").matches) return;

  document.querySelectorAll("[data-tilt]").forEach((card) => {
    let waiting = false; // true while a repaint is already scheduled
    let event = null;

    function paint() {
      waiting = false;
      const { rx, ry } = tiltAngles(event.clientX, event.clientY, card.getBoundingClientRect());
      card.style.transform = `perspective(900px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
    }

    card.addEventListener("pointermove", (e) => {
      event = e;
      card.classList.add("tilting");           // follow the pointer quickly
      if (!waiting) { waiting = true; requestAnimationFrame(paint); }
    });
    card.addEventListener("pointerleave", () => {
      event = null;
      card.classList.remove("tilting");        // glide back slowly
      card.style.transform = "";
    });
  });
})();

if (typeof module !== "undefined") module.exports = { tiltAngles, TILT_MAX };
