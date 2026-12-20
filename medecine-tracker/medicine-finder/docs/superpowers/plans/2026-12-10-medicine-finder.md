# Medicine Finder Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a person check which pharmacy has a medicine before leaving home.

**Architecture:** A static page. Sample data, search logic and screen code live in separate files. No server or database.

**Tech Stack:** HTML, CSS, JavaScript; Node's built-in test runner (`node --test`).

**Spec:** No separate design document. Demo option A: search a medicine, see pharmacies, stock status and how old the information is.

## Global Constraints

- Pharmacy names and stock are made up, and the page says "Demo: sample data".
- The page works by double-clicking `index.html`.
- No orders, payments, accounts or dosing advice.

## Review Focus

- Empty or spaces-only search: show no results.
- Capitals or extra spaces: still find the medicine.
- Unknown medicine: show "No pharmacy in this demo lists that medicine."
- Part of a name: each result shows the full medicine name.
- Old or future date: show the true age; a future date reads "updated today".

---

### Task 1: Sample data and search

**Files:**
- Create: `data.js`, `search.js`
- Test: `search.test.js`

**Interfaces:**
- Produces: `PHARMACIES: {id, name, area}[]`
- Produces: `STOCK: {pharmacyId, medicine, inStock, updated}[]`, `updated` as `"YYYY-MM-DD"`
- Produces: `findMedicine(query, pharmacies, stock)` returning `{name, area, medicine, inStock, updated}[]`
- Produces: `ageLabel(updated, today)` returning a string; both arguments are `"YYYY-MM-DD"`

- [ ] **Step 1: Write the failing tests**

```javascript
const test = require("node:test");
const assert = require("node:assert");
const { findMedicine, ageLabel } = require("./search.js");

const pharmacies = [{ id: 1, name: "A", area: "North" }, { id: 2, name: "B", area: "South" }];
const stock = [
  { pharmacyId: 1, medicine: "Amoxicillin", inStock: false, updated: "2026-12-10" },
  { pharmacyId: 2, medicine: "Amoxicillin", inStock: true, updated: "2026-12-05" },
];

test("finds despite capitals and spaces, in stock first", () => {
  const names = findMedicine("  AMOX ", pharmacies, stock).map(r => r.name);
  assert.deepStrictEqual(names, ["B", "A"]);
  assert.strictEqual(findMedicine("amox", pharmacies, stock)[0].medicine, "Amoxicillin");
});

test("empty or unknown search gives nothing", () => {
  assert.deepStrictEqual(findMedicine("   ", pharmacies, stock), []);
  assert.deepStrictEqual(findMedicine("zzz", pharmacies, stock), []);
});

test("age of information", () => {
  assert.strictEqual(ageLabel("2026-12-10", "2026-12-10"), "updated today");
  assert.strictEqual(ageLabel("2026-12-09", "2026-12-10"), "updated 1 day ago");
  assert.strictEqual(ageLabel("2026-12-05", "2026-12-10"), "updated 5 days ago");
  assert.strictEqual(ageLabel("2026-12-11", "2026-12-10"), "updated today");
});
```

- [ ] **Step 2: Run `node --test`.** Expected: FAIL, `search.js` not found.
- [ ] **Step 3: Write `data.js`** with 3 pharmacies and 4 medicines, including both stock states.
- [ ] **Step 4: Write `search.js`.** Sort in stock first, then newest update. End with `if (typeof module !== "undefined") module.exports = { findMedicine, ageLabel };` so it works in both Node and the browser.
- [ ] **Step 5: Run `node --test`.** Expected: 3 tests pass.
- [ ] **Step 6: Commit** with message `feat: add sample data and medicine search`.

### Task 2: The page

**Files:**
- Create: `index.html`, `style.css`, `app.js`

**Interfaces:**
- Consumes: `PHARMACIES`, `STOCK`, `findMedicine`, `ageLabel` from Task 1

- [ ] **Step 1: Write `index.html`** with the "Demo: sample data" notice, `<input id="search">` and `<ul id="results">`; load `data.js`, `search.js`, `app.js` in that order.
- [ ] **Step 2: Write `app.js`.** On each keystroke, show pharmacy name, area, medicine, "In stock" or "Out of stock", and the age label. Use `textContent`. Take today's date from the device's local time.
- [ ] **Step 3: Write `style.css`.** One column, readable on a 360px-wide phone.
- [ ] **Step 4: Check by hand.** Search `amox`, `  AMOX `, `zzz` and nothing. Expected: results as listed in Review Focus.
- [ ] **Step 5: Commit** with message `feat: add medicine finder page`.
