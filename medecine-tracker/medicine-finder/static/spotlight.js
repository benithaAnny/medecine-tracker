// Cursor spotlight: a soft glow follows the mouse, and cards light up under it.
(function () {
  const light = document.getElementById("spotlight");
  let x = 0;
  let y = 0;
  let waiting = false; // true while a repaint is already scheduled

  function paint() {
    waiting = false;
    light.style.setProperty("--mx", x + "px"); // CSS reads these two numbers
    light.style.setProperty("--my", y + "px");
    light.classList.add("on");
  }

  document.addEventListener("pointermove", (event) => {
    x = event.clientX;
    y = event.clientY;
    if (!waiting) { waiting = true; requestAnimationFrame(paint); } // at most once per frame

    // The card under the pointer gets its own glow position (works for cards added later too).
    const card = event.target.closest(".glass, #results .card");
    if (card) {
      const box = card.getBoundingClientRect();
      card.style.setProperty("--x", event.clientX - box.left + "px");
      card.style.setProperty("--y", event.clientY - box.top + "px");
    }
  });

  // Switch the glow off when the mouse leaves the window.
  document.documentElement.addEventListener("pointerleave", () => light.classList.remove("on"));
})();
