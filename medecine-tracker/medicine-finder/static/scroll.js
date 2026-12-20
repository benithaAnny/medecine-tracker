// Scroll effects: progress bar, parallax layers, and reveal-on-scroll.
(function () {
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const bar = document.getElementById("progress");
  const blobs = document.querySelectorAll(".blob");
  const heroContent = document.querySelector(".hero-content");
  let waiting = false; // true while an update is already scheduled

  function update() {
    waiting = false;
    const y = window.scrollY;
    const max = document.documentElement.scrollHeight - window.innerHeight;
    bar.style.transform = `scaleX(${max > 0 ? y / max : 0})`;
    if (calm) return;

    // Parallax: background glows drift upward slower than the page scrolls.
    blobs.forEach((blob) => {
      blob.style.transform = `translate3d(0, ${-y * blob.dataset.speed}px, 0)`;
    });
    // The hero text scrolls slower than the page and fades away.
    heroContent.style.transform = `translate3d(0, ${y * 0.3}px, 0)`;
    heroContent.style.opacity = Math.max(0, 1 - y / (window.innerHeight * 0.7));
  }

  window.addEventListener("scroll", () => {
    if (!waiting) { waiting = true; requestAnimationFrame(update); } // at most once per frame
  }, { passive: true });
  update();

  // Reveal: elements flip up the first time they come into view.
  const reveals = document.querySelectorAll(".reveal");
  if (calm || !("IntersectionObserver" in window)) {
    reveals.forEach((el) => el.classList.add("in"));
    return;
  }
  const watcher = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add("in");
        watcher.unobserve(entry.target);
      }
    });
  }, { threshold: 0.2 });
  reveals.forEach((el) => watcher.observe(el));
})();
