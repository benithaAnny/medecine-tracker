const test = require("node:test");
const assert = require("node:assert");
const { tiltAngles } = require("./static/tilt.js");

const box = { left: 100, top: 100, width: 200, height: 100 };

test("centre of the box: no tilt", () => {
  const { rx, ry } = tiltAngles(200, 150, box);
  assert.strictEqual(rx + 0, 0);
  assert.strictEqual(ry, 0);
});

test("edges lean toward the pointer, at most 8 degrees", () => {
  assert.deepStrictEqual(tiltAngles(300, 150, box), { rx: -0, ry: 8 });   // right edge
  assert.deepStrictEqual(tiltAngles(100, 150, box), { rx: -0, ry: -8 });  // left edge
  assert.strictEqual(tiltAngles(200, 100, box).rx, 8);                    // top edge
  assert.strictEqual(tiltAngles(200, 200, box).rx, -8);                   // bottom edge
});

test("a pointer far outside the box is clamped to 8 degrees", () => {
  const { rx, ry } = tiltAngles(5000, -5000, box);
  assert.strictEqual(ry, 8);
  assert.strictEqual(rx, 8);
});
