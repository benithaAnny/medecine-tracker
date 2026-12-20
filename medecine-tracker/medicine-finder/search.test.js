const test = require("node:test");
const assert = require("node:assert");
const { ageLabel } = require("./static/search.js");

test("age of information", () => {
  assert.strictEqual(ageLabel("2026-12-10", "2026-12-10"), "updated today");
  assert.strictEqual(ageLabel("2026-12-09", "2026-12-10"), "updated 1 day ago");
  assert.strictEqual(ageLabel("2026-12-05", "2026-12-10"), "updated 5 days ago");
  assert.strictEqual(ageLabel("2026-12-11", "2026-12-10"), "updated today");
});
