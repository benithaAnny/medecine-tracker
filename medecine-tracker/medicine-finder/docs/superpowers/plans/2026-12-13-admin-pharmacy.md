# Admin and Pharmacy Accounts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pharmacies log in and notify what medicines they have; the admin reviews each notification, sees stock per pharmacy, and customers search only approved stock.

**Architecture:** Flask app (`server.py`) over a SQLite data layer (`db.py`). Public page and finder are served from `templates/index.html` plus `static/`; the finder calls `/api/search`. Login, pharmacy and admin pages are server-rendered Jinja templates in the same dark 3D style as the public page.

**Tech Stack:** Python 3.13, Flask 3.1, Werkzeug 3.1 (password hashing), SQLite, stdlib `unittest`, Bootstrap CSS, Three.js 0.149 (already in `static/vendor`).

**Spec:** The design agreed in the conversation (accounts for pharmacies, admin reviews before anything is public, 3D login pages). No separate spec file.

## Global Constraints

- Only dependency beyond the standard library: `flask` (brings werkzeug). No other pip packages.
- Roles: `admin` and `pharmacy`. No self-sign-up anywhere. The first admin is created only by the command `flask --app server create-admin USERNAME` (password read with `getpass`, minimum 8 characters).
- Passwords stored hashed with `werkzeug.security.generate_password_hash`. Minimum password length 8.
- Every POST route checks a CSRF token stored in the session; a missing or wrong token returns 400.
- Session cookie: `HttpOnly`, `SameSite=Lax`. `SECRET_KEY` comes from env `SECRET_KEY`, else from `instance/secret_key` (created on first run, never committed). `instance/`, `*.db`, `__pycache__/` are git-ignored.
- A stock record holds only: pharmacy, medicine name, in stock or out of stock, date updated (`YYYY-MM-DD`). No quantities, no prices.
- Nothing is public until the admin approves it. Customers see only rows in `stock`.
- Login failure message is identical for unknown user and wrong password: `Wrong username or password.`
- Login pages share the public page's look: dark theme, frosted glass, the Three.js scene, cursor spotlight, plus a glass card that tilts toward the pointer. Reduced-motion users get no tilt and no animation.
- Medicine names: stripped, inner whitespace collapsed to single spaces, 1 to 80 characters, matched case-insensitively.

## Review Focus

- A pharmacy user requesting `/admin` or any admin POST gets 403; a logged-out user is redirected to `/login`.
- Pharmacy A cannot see or change pharmacy B's notifications; admin cannot be impersonated by posting a `pharmacy_id`.
- Approving the same notification twice (or approving a rejected one) changes nothing the second time and shows an error, not a crash.
- `%` and `_` in a search query match literally; a query containing quotes or SQL never errors.
- A medicine name containing `<script>` is shown as text on every page, including the public finder.
- Same medicine typed `amoxicillin` and `Amoxicillin ` updates one stock row, not two.
- Five wrong passwords for one username within 10 minutes locks that username out for the rest of the window, even with the right password.
- After login the session id is replaced (`session.clear()` before setting the user); logout clears the session; `/login` has no `next` redirect parameter.

---

### Task 1: Data layer

**Files:**
- Create: `db.py`
- Test: `test_db.py`

**Interfaces:**
- Produces: `connect(path: str) -> sqlite3.Connection`: row_factory `sqlite3.Row`, `PRAGMA foreign_keys=ON`, creates the schema if missing. `":memory:"` works.
- Produces: `clean_medicine(text: str) -> str`: strips, collapses whitespace; raises `ValueError` if the result is empty or over 80 characters.
- Produces: `create_user(conn, username: str, password: str, role: str, pharmacy_id: int | None = None) -> int`: `ValueError` for a duplicate username (case-insensitive), role not in `admin`/`pharmacy`, password under 8 characters, empty username, or role `pharmacy` without `pharmacy_id`.
- Produces: `check_login(conn, username: str, password: str) -> sqlite3.Row | None`: returns the user row (`id, username, role, pharmacy_id`) or `None`. Username compared case-insensitively.
- Produces: `create_pharmacy(conn, name: str, area: str) -> int`: `ValueError` for an empty name or a duplicate name.
- Produces: `list_pharmacies(conn) -> list[sqlite3.Row]`: ordered by name, columns `id, name, area`.
- Produces: `submit_notification(conn, pharmacy_id: int, medicine: str, in_stock: bool) -> int`: stores status `pending`.
- Produces: `decide_notification(conn, notification_id: int, approve: bool, today: str) -> None`: `ValueError` if the notification does not exist or is not `pending`. Approve sets status `approved` and upserts `stock` with `updated = today`; reject sets `rejected`. Both set `decided = today`.
- Produces: `set_stock(conn, pharmacy_id: int, medicine: str, in_stock: bool, today: str) -> None`: upsert, key is (pharmacy, medicine case-insensitive); the stored spelling is the latest one given.
- Produces: `delete_stock(conn, pharmacy_id: int, medicine: str) -> None`
- Produces: `pending_notifications(conn) -> list[sqlite3.Row]`: oldest first; columns `id, pharmacy_id, pharmacy_name, medicine, in_stock, created`.
- Produces: `notifications_for(conn, pharmacy_id: int) -> list[sqlite3.Row]`: newest first, columns `id, medicine, in_stock, status, created`.
- Produces: `stock_by_pharmacy(conn) -> list[sqlite3.Row]`: ordered by pharmacy name then medicine; columns `pharmacy_id, pharmacy_name, medicine, in_stock, updated`. Pharmacies with no stock are not listed.
- Produces: `search_stock(conn, query: str) -> list[dict]`: dict keys exactly `name, area, medicine, inStock (bool), updated`. Query stripped and lowercased; empty gives `[]`; substring match on medicine; `%`, `_` and `\` in the query match literally. Sort: in stock first, then newest `updated` first, then pharmacy name.

Schema: tables `pharmacies(id, name UNIQUE COLLATE NOCASE, area)`, `users(id, username UNIQUE COLLATE NOCASE, password_hash, role CHECK, pharmacy_id REFERENCES pharmacies)`, `stock(pharmacy_id, medicine COLLATE NOCASE, in_stock INTEGER, updated TEXT, PRIMARY KEY(pharmacy_id, medicine))`, `notifications(id, pharmacy_id, medicine, in_stock INTEGER, status CHECK in pending/approved/rejected default pending, created TEXT, decided TEXT)`. `created` is today's date `YYYY-MM-DD` taken inside `submit_notification`.

- [ ] **Step 1: Write failing tests in `test_db.py`** (`unittest`, in-memory db, one `TestCase` per area). Tests, with assertions:
  - `test_clean_medicine`: `"  Amoxi   cillin "` gives `"Amoxi cillin"`; `""`, `"   "` and `"x" * 81` raise `ValueError`.
  - `test_create_user_rules`: duplicate username in different case, password `"short"`, role `"boss"`, role `pharmacy` without pharmacy all raise `ValueError`.
  - `test_login`: right password returns a row with the role; wrong password and unknown user return `None`; the stored `password_hash` is not the password and starts with a werkzeug scheme (`scrypt:` or `pbkdf2:`).
  - `test_approve_adds_stock_once`: submit, approve with `today="2026-12-13"`; `stock_by_pharmacy` has one row with `updated == "2026-12-13"`; approving again raises `ValueError`; rejecting an approved one raises `ValueError`.
  - `test_reject_adds_nothing`: reject leaves `stock_by_pharmacy` empty.
  - `test_set_stock_case_insensitive`: `set_stock` with `"amoxicillin"` then `"Amoxicillin "` leaves exactly one row, spelled `"Amoxicillin"`.
  - `test_search_rules`: capitals and spaces in the query; empty and spaces-only give `[]`; in-stock first then newest; `%` returns `[]` when no medicine contains a literal `%`; a query of `"'; DROP TABLE stock; --"` returns `[]` and the table still exists; result dict has exactly the five keys with `inStock` a `bool`.
  - `test_notifications_for_is_private`: pharmacy A's list never contains pharmacy B's notification.
- [ ] **Step 2: Run `python3 -m unittest test_db -v`.** Expected: FAIL, `No module named 'db'`.
- [ ] **Step 3: Implement `db.py`** exactly to the interfaces above. Use parameterised queries only. Escape LIKE with `ESCAPE '\'`.
- [ ] **Step 4: Run `python3 -m unittest test_db -v`.** Expected: all pass, output clean.
- [ ] **Step 5: Commit** `feat: add data layer for pharmacies, stock and notifications`.

### Task 2: Server, login and pages (plain templates)

**Files:**
- Create: `server.py`, `templates/base.html`, `templates/login.html`, `templates/pharmacy.html`, `templates/admin.html`, `templates/password.html`
- Modify: none
- Test: `test_server.py`

**Interfaces:**
- Consumes: everything in `db.py` (Task 1).
- Produces: `create_app(db_path: str | None = None, secret_key: str | None = None) -> Flask`. With `db_path=None` the file is `instance/medicine.db`. `app.config["TESTING"]` disables the login throttle clock only by letting tests pass a `today` via `app.config["TODAY"]` (a callable returning `YYYY-MM-DD`; default uses the real date) and the throttle clock via `app.config["NOW"]` (callable returning seconds, default `time.time`).
- Produces CLI command `create-admin USERNAME` (Flask CLI; prompts with `getpass`, asks twice) on the app returned by `create_app`, plus module-level `app = create_app()` is NOT created at import time; `flask --app server` finds `create_app` by the factory convention.
- Produces routes (all HTML unless noted):
  - `GET /` renders `templates/index.html` (unchanged by this task).
  - `GET /api/search?q=` returns JSON list from `db.search_stock`; response header `Cache-Control: no-store`.
  - `GET, POST /login` (fields `username`, `password`, `csrf_token`); success: `session.clear()`, store `user_id`, redirect to `/admin` for admin or `/pharmacy` for pharmacy; failure: status 200, page shows `Wrong username or password.`; throttle: 5 failures per username (lowercased) inside 600 seconds blocks further attempts for that username with status 429 and `Too many attempts. Try again in a few minutes.`
  - `POST /logout` (field `csrf_token`) clears the session, redirects to `/login`.
  - `GET, POST /pharmacy` (role pharmacy only; fields `medicine`, `in_stock` with values `yes`/`no`, `csrf_token`): submits a notification for the logged-in pharmacy's own `pharmacy_id` only; invalid medicine shows the `ValueError` message on the page with status 400; page lists the pharmacy's notifications with their status.
  - `GET, POST /account/password` (any logged-in role; fields `current_password`, `new_password`, `csrf_token`): checks the current password, enforces length 8, updates the hash. Add `db.change_password(conn, user_id, new_password)` to `db.py` with a test in `test_db.py` (`ValueError` under 8 characters).
  - `GET /admin` (role admin only): lists pending notifications and stock by pharmacy and the pharmacy list.
  - `POST /admin/notifications/<int:nid>/approve` and `/reject` (field `csrf_token`): call `db.decide_notification`; on `ValueError` flash the message and redirect back to `/admin`, no crash.
  - `POST /admin/stock` (fields `pharmacy_id`, `medicine`, `in_stock`, `csrf_token`) adds or changes stock directly; `POST /admin/stock/delete` (fields `pharmacy_id`, `medicine`, `csrf_token`).
  - `POST /admin/pharmacies` (fields `name`, `area`, `username`, `csrf_token`): creates the pharmacy and a pharmacy user with a random 12-character password from `secrets`; the password is shown once on the redirected admin page via `flash` and never stored in plain text.
- Guards: logged-out access to a protected route redirects to `/login` (302); wrong role returns 403. Form field names and routes above are fixed; templates must use exactly these names.
- Templates in this task are plain Bootstrap markup extending `base.html` (which links `/static/vendor/bootstrap.min.css` and `/static/style.css`, shows flashed messages, and puts the CSRF token in each form as a hidden `csrf_token` input via a `csrf_token()` Jinja function). Styling and 3D come in Task 3.

- [ ] **Step 1: Write failing tests in `test_server.py`** using `create_app(":memory:"-style temp file)` and `app.test_client()`. A helper creates an admin, two pharmacies each with a user, and logs a client in by fetching the CSRF token from `/login`. Tests, with assertions:
  - `test_public_search_empty_then_approved_only`: `/api/search?q=amox` returns `[]`; after the pharmacy submits and the admin approves, it returns one item with the five keys.
  - `test_pending_not_public`: before approval the search stays empty.
  - `test_login_errors_identical`: unknown user and wrong password both show `Wrong username or password.`
  - `test_roles`: logged-out `GET /admin` is 302 to `/login`; pharmacy `GET /admin` is 403; admin `GET /pharmacy` is 403; pharmacy POST to `/admin/stock` is 403.
  - `test_csrf_required`: `POST /login`, `/pharmacy`, `/admin/stock`, `/logout` without a token each return 400.
  - `test_pharmacy_cannot_spoof`: posting an extra `pharmacy_id` to `/pharmacy` still creates the notification for the session's own pharmacy.
  - `test_double_approve`: second approve redirects with a flashed message and status stays 302, stock unchanged.
  - `test_xss_escaped`: a medicine named `<script>alert(1)</script>` appears escaped (`&lt;script&gt;`) on `/pharmacy` and `/admin`, and the raw string does not appear.
  - `test_admin_creates_pharmacy_account`: after `POST /admin/pharmacies`, the flashed page contains a 12-character password that logs the new user in; the database holds no plain-text copy (`password_hash` column does not equal it).
  - `test_throttle`: five wrong passwords for `Ann` (using `app.config["NOW"]`), then the correct one returns 429; after advancing `NOW` by 601 seconds the correct password works.
  - `test_login_resets_session` and `test_logout`: a value put in the session before login is gone after; after logout `/admin` redirects to `/login`.
  - `test_change_password`: wrong current password is rejected; correct one lets the new password log in and the old one fail.
  - `test_create_admin_command`: use `app.test_cli_runner()` with input `secretpass\nsecretpass\n` and username `boss`; `check_login` then succeeds with role `admin`; a password under 8 characters exits with an error.
- [ ] **Step 2: Run `python3 -m unittest test_server -v`.** Expected: FAIL, `No module named 'server'`.
- [ ] **Step 3: Implement `server.py`** to the interfaces above: factory, secret key loading, one `get_db()` per request closed at teardown, `login_required(role)` decorator, CSRF helpers, in-memory throttle dict, the CLI command, `Cache-Control: no-store` on `/api/search`, and `SESSION_COOKIE_HTTPONLY=True`, `SESSION_COOKIE_SAMESITE="Lax"`. Add `db.change_password` and its test.
- [ ] **Step 4: Implement the five templates** with the exact route and field names; use Jinja autoescape (no `|safe`).
- [ ] **Step 5: Run `python3 -m unittest -v`** (both test files). Expected: all pass, output clean.
- [ ] **Step 6: Commit** `feat: add Flask server with login, pharmacy notifications and admin review`.

### Task 3: 3D pages and live finder

**Files:**
- Modify: `templates/base.html`, `templates/login.html`, `templates/pharmacy.html`, `templates/admin.html`, `templates/password.html`, `templates/index.html`, `static/style.css`, `static/app.js`, `static/search.js`, `search.test.js`
- Create: `static/tilt.js`

**Interfaces:**
- Consumes: routes and field names from Task 2 (unchanged); `GET /api/search?q=` returning `[{name, area, medicine, inStock, updated}]`.
- Consumes: `ageLabel(updated, today)` in `static/search.js`; `scene.js`, `spotlight.js`, `scroll.js` as they are now.
- Produces: `static/tilt.js`, which tilts every element with `data-tilt` toward the pointer (max 8 degrees, restores on leave, does nothing under `prefers-reduced-motion` or `(hover: none)`).

- [ ] **Step 1: Public finder uses the server.** In `static/app.js`, replace the local `findMedicine` call with `fetch("/api/search?q=" + encodeURIComponent(query))` (wait 200 ms after the last keystroke; ignore a response if the box has changed since; on a failed request show `Could not reach the server. Try again.` in `#message`). Rendering stays as it is. Unknown medicine message becomes `No pharmacy has listed that medicine yet.` In `static/search.js` keep only `ageLabel` and its export. In `search.test.js` keep only the `ageLabel` test. In `templates/index.html` remove the `Demo: sample data` notice, the `All pharmacies and stock shown are made up.` footer line and the `Medicine Finder · demo` eyebrow's "· demo"; add a small `Staff login` link to `/login` in the footer.
- [ ] **Step 2: `base.html` becomes the shared 3D shell.** Includes the canvas `#scene`, `#progress` is not needed, `#spotlight`, two `.blob`s, Bootstrap dark theme, `scene.js` and `spotlight.js`, and a `<main class="auth">` block that centres content; flashed messages as Bootstrap alerts inside the glass card.
- [ ] **Step 3: Login page.** One centred frosted-glass card with `data-tilt`, a floating 3D-looking title, inputs with the pressed-in look, a raised green button, error text in a red alert; the card flips up when the page loads. Same look for `password.html`.
- [ ] **Step 4: Pharmacy and admin pages.** Glass panels with the raised stock badges (green in stock, red out of stock), a notification form, status badges (pending yellow, approved green, rejected red), admin inbox with Approve and Reject buttons, stock-by-pharmacy table grouped by pharmacy, add-stock and add-pharmacy forms, top bar with the user's name and a Log out button (POST with CSRF).
- [ ] **Step 5: Check in a real browser.** Start the server with a temp database and a seeded admin, pharmacy and notification; with Playwright at 1280 and 360 pixels wide, load `/`, `/login`, `/pharmacy`, `/admin` and check: no console errors, no horizontal scroll, the canvas is present, the tilt attribute is set on the login card, a search from `/` returns the approved row. Save screenshots to the scratchpad directory only (not the project).
- [ ] **Step 6: Run `python3 -m unittest -v` and `node --test`.** Expected: all pass.
- [ ] **Step 7: Commit** `feat: 3D login, pharmacy and admin pages; finder reads live stock`.
