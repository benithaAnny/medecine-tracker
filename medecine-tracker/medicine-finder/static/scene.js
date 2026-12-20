// The 3D background: one big two-tone capsule plus floating pills.
// Scrolling moves and spins them, and the mouse nudges the camera (parallax).
(function () {
  const canvas = document.getElementById("scene");
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  } catch (error) {
    canvas.remove(); // no WebGL on this device: the page still works without the scene
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
  camera.position.z = 9;

  // Lights: soft all-round light, a bright "sun", and a blue glow from the left.
  scene.add(new THREE.AmbientLight(0xffffff, 0.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(4, 6, 6);
  scene.add(sun);
  const glow = new THREE.PointLight(0x5aa2ff, 2, 30);
  glow.position.set(-6, -2, 4);
  scene.add(glow);

  // Glossy plastic look.
  function material(color) {
    return new THREE.MeshPhysicalMaterial({ color, roughness: 0.25, clearcoat: 1, clearcoatRoughness: 0.1 });
  }

  // A capsule is two halves, each a cylinder with a rounded end.
  function makeCapsule(colorA, colorB) {
    const group = new THREE.Group();
    const body = new THREE.CylinderGeometry(0.5, 0.5, 0.9, 32);
    const end = new THREE.SphereGeometry(0.5, 32, 16);
    [[colorA, 1], [colorB, -1]].forEach(([color, side]) => {
      const m = material(color);
      const middle = new THREE.Mesh(body, m);
      middle.position.y = side * 0.45;
      const tip = new THREE.Mesh(end, m);
      tip.position.y = side * 0.9;
      group.add(middle, tip);
    });
    return group;
  }

  // The big capsule in the middle of the story.
  const hero = makeCapsule(0x3b82f6, 0xf4f7f5);
  scene.add(hero);

  // Small floating pills and tablets at different depths.
  const colors = [0x3b82f6, 0x93c5fd, 0xf4f7f5, 0x1e40af, 0x60a5fa];
  const floaters = [];
  for (let i = 0; i < 18; i++) {
    const color = colors[i % colors.length];
    let object;
    if (i % 3 === 0) {
      object = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.5, 0.22, 32), material(color)); // round tablet
      object.scale.setScalar(0.3 + Math.random() * 0.3);
    } else {
      object = makeCapsule(color, 0xf4f7f5);                                                    // small capsule
      object.scale.setScalar(0.18 + Math.random() * 0.2);
    }
    const z = -7 + Math.random() * 8;
    object.position.set(-7 + Math.random() * 14, -7 + Math.random() * 14, z);
    scene.add(object);
    floaters.push({
      object,
      baseY: object.position.y,
      depth: (z + 8) / 9,                 // nearer pills (bigger number) move more when you scroll
      speed: 0.5 + Math.random(),
      phase: Math.random() * 6,
      spin: 0.003 + Math.random() * 0.006,
    });
  }

  function smoothstep(a, b, x) {
    const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
    return t * t * (3 - 2 * t);
  }

  let target = 0;   // where the page is scrolled to (0 top, 1 bottom)
  let smooth = 0;   // follows the target gently, so movement feels soft
  let mouseX = 0;
  let mouseY = 0;

  function readScroll() {
    const max = document.documentElement.scrollHeight - window.innerHeight;
    target = max > 0 ? window.scrollY / max : 0;
  }

  function draw(time) {
    smooth += (target - smooth) * 0.08;
    const p = smooth;
    const wide = camera.aspect > 1;

    // Big capsule: drifts side to side, spins as you scroll, shrinks near the search box.
    hero.position.x = wide ? 3.4 * Math.cos(p * Math.PI * 2) : 0;
    hero.position.y = (wide ? 0 : 2.1) + Math.sin(time) * 0.15 - p * 1.2;
    hero.rotation.z = 0.6;
    hero.rotation.y = time * 0.4 + p * Math.PI * 6;
    hero.rotation.x = Math.sin(time * 0.5) * 0.2 + p * 2;
    hero.scale.setScalar((wide ? 1.3 : 0.85) * (1 - 0.45 * smoothstep(0.55, 1, p)));

    // Small pills: bob up and down, tumble, and drift upward at different speeds (parallax).
    floaters.forEach((f) => {
      const y = f.baseY + Math.sin(time * f.speed + f.phase) * 0.3 + p * f.depth * 10;
      f.object.position.y = ((y + 14) % 14 + 14) % 14 - 7; // wrap around so they never run out
      f.object.rotation.x += f.spin;
      f.object.rotation.y += f.spin * 0.7;
    });

    // Mouse parallax: the camera leans toward the pointer.
    camera.position.x += (mouseX * 0.8 - camera.position.x) * 0.05;
    camera.position.y += (-mouseY * 0.5 - camera.position.y) * 0.05;
    camera.lookAt(0, 0, 0);

    renderer.render(scene, camera);
  }

  function resize() {
    renderer.setSize(window.innerWidth, window.innerHeight, false);
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    if (calm) draw(0);
  }

  window.addEventListener("resize", resize);
  resize();

  if (calm) {
    draw(0); // reduced motion: one still picture, no animation
    return;
  }

  window.addEventListener("scroll", readScroll, { passive: true });
  window.addEventListener("pointermove", (event) => {
    mouseX = event.clientX / window.innerWidth * 2 - 1;
    mouseY = event.clientY / window.innerHeight * 2 - 1;
  });
  readScroll();
  smooth = target;

  function loop(ms) {
    draw(ms / 1000);
    requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);
})();
