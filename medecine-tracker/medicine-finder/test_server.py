"""Tests for server.py. Run with: python3 -m unittest test_server -v

Every test builds its own app on a database file inside a temporary folder,
so nothing is ever written to the project directory.
"""
import os
import re
import tempfile
import unittest
import unittest.mock
from unittest import mock

import db
import server

XSS = "<script>alert(1)</script>"


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db_path = os.path.join(tmp.name, "test.db")
        self.app = server.create_app(self.db_path, secret_key="test-secret")
        self.app.config["TESTING"] = True  # real errors show up as test errors
        self.today = "2026-12-13"
        self.now = 1000.0
        self.app.config["TODAY"] = lambda: self.today
        self.app.config["NOW"] = lambda: self.now

        # One admin, two pharmacies, one user for each pharmacy.
        conn = db.connect(self.db_path)
        self.pa = db.create_pharmacy(conn, "Alpha Pharmacy", "Kigali")
        self.pb = db.create_pharmacy(conn, "Beta Pharmacy", "Huye")
        db.create_user(conn, "boss", "adminpass1", "admin")
        db.create_user(conn, "Ann", "annpass123", "pharmacy", self.pa)
        db.create_user(conn, "Ben", "benpass123", "pharmacy", self.pb)
        conn.close()

    # ----- helpers -----

    def token(self, client):
        """Get the CSRF token for this client's session (from the login page)."""
        page = client.get("/login").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)

    def post(self, client, url, data=None, token=True):
        """POST a form, adding the CSRF token unless token=False."""
        data = dict(data or {})
        if token:
            data["csrf_token"] = self.token(client)
        return client.post(url, data=data)

    def login(self, username, password):
        """Return a new test client that is logged in."""
        client = self.app.test_client()
        resp = self.post(client, "/login", {"username": username, "password": password})
        self.assertEqual(resp.status_code, 302, "login failed")
        return client

    def admin(self):
        return self.login("boss", "adminpass1")

    def ann(self):
        return self.login("Ann", "annpass123")

    def ben(self):
        return self.login("Ben", "benpass123")

    def notify(self, client, medicine, in_stock="yes"):
        return self.post(client, "/pharmacy", {"medicine": medicine, "in_stock": in_stock})

    def search(self, q):
        return self.app.test_client().get("/api/search", query_string={"q": q})

    def rows(self, sql, args=()):
        conn = db.connect(self.db_path)
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    def pending_id(self):
        return self.rows("SELECT id FROM notifications WHERE status='pending'")[0][0]


class PublicTests(ServerTest):
    def test_home_page(self):
        resp = self.app.test_client().get("/")
        self.assertEqual(resp.status_code, 200)

    def test_public_search_empty_then_approved_only(self):
        self.assertEqual(self.search("amox").get_json(), [])
        self.notify(self.ann(), "Amoxicillin")
        self.post(self.admin(), "/admin/notifications/%d/approve" % self.pending_id())
        resp = self.search("amox")
        hits = resp.get_json()
        self.assertEqual(len(hits), 1)
        self.assertEqual(set(hits[0]), {"name", "area", "medicine", "inStock", "updated"})
        self.assertEqual(resp.headers["Cache-Control"], "no-store")

    def test_pending_not_public(self):
        self.notify(self.ann(), "Amoxicillin")
        self.assertEqual(self.search("amox").get_json(), [])

    def test_search_wildcards_and_sql_do_not_break(self):
        conn = db.connect(self.db_path)
        db.set_stock(conn, self.pa, "Amoxicillin", True, self.today)
        conn.close()
        for q in ("%", "_", "\\", "'", '"; DROP TABLE stock; --', "' OR '1'='1"):
            resp = self.search(q)
            self.assertEqual(resp.status_code, 200, q)
            self.assertEqual(resp.get_json(), [], q)
        self.assertEqual(len(self.search("amox").get_json()), 1)  # table survived

    def test_xss_name_is_plain_data_in_api(self):
        conn = db.connect(self.db_path)
        db.set_stock(conn, self.pa, XSS, True, self.today)
        conn.close()
        resp = self.search("script")
        self.assertEqual(resp.mimetype, "application/json")
        self.assertEqual(resp.get_json()[0]["medicine"], XSS)


class LoginTests(ServerTest):
    def test_login_errors_identical(self):
        c = self.app.test_client()
        pages = []
        for user, pw in (("nobody", "whatever123"), ("Ann", "wrongpass12")):
            resp = self.post(c, "/login", {"username": user, "password": pw})
            self.assertEqual(resp.status_code, 200)
            self.assertIn("Wrong username or password.", resp.get_data(as_text=True))
            pages.append(resp.get_data(as_text=True))
        # Unknown user and wrong password give exactly the same page.
        self.assertEqual(pages[0], pages[1])

    def test_login_redirects_by_role(self):
        c = self.app.test_client()
        r = self.post(c, "/login", {"username": "boss", "password": "adminpass1"})
        self.assertEqual(r.headers["Location"], "/admin")
        c = self.app.test_client()
        r = self.post(c, "/login", {"username": "ann", "password": "annpass123"})
        self.assertEqual(r.headers["Location"], "/pharmacy")

    def test_no_next_redirect(self):
        c = self.app.test_client()
        data = {"username": "boss", "password": "adminpass1",
                "next": "http://evil.example/", "csrf_token": self.token(c)}
        r = c.post("/login?next=http://evil.example/", data=data)
        self.assertEqual(r.headers["Location"], "/admin")

    def test_throttle(self):
        c = self.app.test_client()
        for i in range(5):
            r = self.post(c, "/login", {"username": "Ann", "password": "bad-pass-%d" % i})
            self.assertEqual(r.status_code, 200)
        # Locked out, even with the right password; other case of the name too.
        for name in ("Ann", "ANN"):
            r = self.post(c, "/login", {"username": name, "password": "annpass123"})
            self.assertEqual(r.status_code, 429)
            self.assertIn("Too many attempts. Try again in a few minutes.",
                          r.get_data(as_text=True))
        # Other users are not affected.
        self.assertEqual(self.post(c, "/login", {"username": "Ben",
                         "password": "benpass123"}).status_code, 302)
        # After the 10 minute window the lock is gone.
        self.now += 601
        c2 = self.app.test_client()
        r = self.post(c2, "/login", {"username": "Ann", "password": "annpass123"})
        self.assertEqual(r.status_code, 302)

    def test_throttle_memory_is_capped(self):
        self.app.config["MAX_TRACKED_USERNAMES"] = 2
        c = self.app.test_client()
        for name in ("x1", "x2"):  # fills the table
            self.post(c, "/login", {"username": name, "password": "nope-nope"})
        # Ann cannot be tracked now, so she is never locked out...
        for i in range(6):
            r = self.post(c, "/login", {"username": "Ann", "password": "bad-pass-%d" % i})
            self.assertEqual(r.status_code, 200)
        # ...but her login still gets the normal password check.
        self.assertEqual(self.post(c, "/login", {"username": "Ann",
                         "password": "annpass123"}).status_code, 302)
        # Once old entries expire there is room again, and the lock works.
        self.now += 601
        for i in range(5):
            self.post(c, "/login", {"username": "Ann", "password": "bad-pass-%d" % i})
        self.assertEqual(self.post(c, "/login", {"username": "Ann",
                         "password": "annpass123"}).status_code, 429)

    def test_login_resets_session(self):
        c = self.app.test_client()
        self.token(c)  # starts a session with a CSRF token
        with c.session_transaction() as s:
            s["planted"] = "x"
        self.post(c, "/login", {"username": "Ann", "password": "annpass123"})
        with c.session_transaction() as s:
            self.assertNotIn("planted", s)
            self.assertIn("user_id", s)

    def test_logout(self):
        c = self.admin()
        self.assertEqual(c.get("/admin").status_code, 200)
        r = self.post(c, "/logout")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        r = c.get("/admin")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        with c.session_transaction() as s:
            self.assertNotIn("user_id", s)

    def test_cookie_flags(self):
        r = self.app.test_client().get("/login")
        cookie = r.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)


class AccessTests(ServerTest):
    def test_roles(self):
        self.assertEqual(self.app.test_client().get("/admin").status_code, 302)
        r = self.app.test_client().get("/admin")
        self.assertTrue(r.headers["Location"].endswith("/login"))
        self.assertTrue(self.app.test_client().get("/pharmacy")
                        .headers["Location"].endswith("/login"))
        ann = self.ann()
        self.assertEqual(ann.get("/admin").status_code, 403)
        self.assertEqual(self.admin().get("/pharmacy").status_code, 403)
        for url, data in (
            ("/admin/stock", {"pharmacy_id": self.pa, "medicine": "X", "in_stock": "yes"}),
            ("/admin/stock/delete", {"pharmacy_id": self.pa, "medicine": "X"}),
            ("/admin/notifications/1/approve", {}),
            ("/admin/notifications/1/reject", {}),
            ("/admin/pharmacies", {"name": "N", "area": "A", "username": "nn"}),
        ):
            self.assertEqual(self.post(ann, url, data).status_code, 403, url)

    def test_logged_out_admin_post_redirects(self):
        c = self.app.test_client()
        r = self.post(c, "/admin/stock", {"pharmacy_id": self.pa, "medicine": "X",
                                          "in_stock": "yes"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))

    def test_admin_cannot_use_pharmacy_page(self):
        admin = self.admin()
        r = self.post(admin, "/pharmacy", {"medicine": "Zinc", "in_stock": "yes"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.rows("SELECT * FROM notifications"), [])

    def test_logged_out_posts_to_every_protected_route_redirect(self):
        c = self.app.test_client()
        for url in ("/admin/stock", "/admin/stock/delete", "/admin/pharmacies",
                    "/admin/notifications/1/approve", "/admin/notifications/1/reject",
                    "/pharmacy", "/account/password"):
            r = self.post(c, url, {})
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r.headers["Location"].endswith("/login"), url)

    def test_security_headers(self):
        c = self.app.test_client()
        for url in ("/login", "/api/search?q=x", "/"):
            r = c.get(url)
            self.assertEqual(r.headers["X-Frame-Options"], "DENY", url)
            self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff", url)

    def test_huge_form_refused(self):
        c = self.app.test_client()
        r = c.post("/login", data={"username": "x" * 20000, "csrf_token": "t"})
        self.assertEqual(r.status_code, 413)

    def test_csrf_required(self):
        ann = self.ann()
        for client, url in ((self.app.test_client(), "/login"), (ann, "/pharmacy"),
                            (self.admin(), "/admin/stock"), (ann, "/logout")):
            r = self.post(client, url, {"username": "Ann", "password": "annpass123"},
                          token=False)
            self.assertEqual(r.status_code, 400, url)
        # A wrong token is refused too.
        r = ann.post("/pharmacy", data={"medicine": "X", "in_stock": "yes",
                                        "csrf_token": "wrong"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.rows("SELECT * FROM notifications"), [])


class PharmacyTests(ServerTest):
    def test_pharmacy_cannot_spoof(self):
        r = self.post(self.ann(), "/pharmacy", {"medicine": "Zinc", "in_stock": "yes",
                                                "pharmacy_id": self.pb})
        self.assertEqual(r.status_code, 302)
        rows = self.rows("SELECT pharmacy_id FROM notifications")
        self.assertEqual([x[0] for x in rows], [self.pa])

    def test_pharmacies_see_only_their_own(self):
        self.notify(self.ann(), "Annonlymedicine")
        page = self.ben().get("/pharmacy").get_data(as_text=True)
        self.assertNotIn("Annonlymedicine", page)
        page = self.ann().get("/pharmacy").get_data(as_text=True)
        self.assertIn("Annonlymedicine", page)
        self.assertIn("pending", page)

    def test_bad_medicine_shows_message(self):
        r = self.notify(self.ann(), "   ")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Medicine name must be 1 to 80 characters.", r.get_data(as_text=True))
        r = self.notify(self.ann(), "Zinc", in_stock="maybe")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.rows("SELECT * FROM notifications"), [])


class AdminTests(ServerTest):
    def test_double_approve(self):
        self.notify(self.ann(), "Amoxicillin")
        nid = self.pending_id()
        admin = self.admin()
        url = "/admin/notifications/%d/approve" % nid
        self.assertEqual(self.post(admin, url).status_code, 302)
        self.today = "2026-12-20"
        r = self.post(admin, url)
        self.assertEqual(r.status_code, 302)
        self.assertIn("Notification was already decided.",
                      admin.get("/admin").get_data(as_text=True))
        self.assertEqual(self.rows("SELECT updated FROM stock")[0][0], "2026-12-13")
        # Rejecting an approved one, and approving a rejected one, change nothing.
        r = self.post(admin, "/admin/notifications/%d/reject" % nid)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.rows("SELECT status FROM notifications")[0][0], "approved")
        self.notify(self.ann(), "Zinc")
        nid2 = self.pending_id()
        self.post(admin, "/admin/notifications/%d/reject" % nid2)
        self.assertEqual(self.post(admin, "/admin/notifications/%d/approve" % nid2)
                         .status_code, 302)
        self.assertEqual(self.search("zinc").get_json(), [])

    def test_decide_unknown_notification(self):
        admin = self.admin()
        for nid in ("999", "99999999999999999999"):
            for action in ("approve", "reject"):
                r = self.post(admin, "/admin/notifications/%s/%s" % (nid, action))
                self.assertEqual(r.status_code, 302, (nid, action))
                self.assertIn("Notification not found.",
                              admin.get("/admin").get_data(as_text=True))

    def test_xss_escaped(self):
        ann = self.ann()
        admin = self.admin()
        # How many real <script tags each page has before the payload exists.
        base = {url: client.get(url).get_data(as_text=True).count("<script")
                for client, url in ((ann, "/pharmacy"), (admin, "/admin"))}
        self.notify(ann, XSS)
        for client, url in ((ann, "/pharmacy"), (admin, "/admin")):
            page = client.get(url).get_data(as_text=True)
            self.assertIn("&lt;script&gt;", page, url)
            self.assertNotIn(XSS, page)
            self.assertEqual(page.count("<script"), base[url], url)
        # Also once it is approved, in the stock table and its delete form.
        self.post(admin, "/admin/notifications/%d/approve" % self.pending_id())
        page = admin.get("/admin").get_data(as_text=True)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn(XSS, page)
        self.assertEqual(page.count("<script"), base["/admin"])

    def test_admin_stock_add_change_delete(self):
        admin = self.admin()
        data = {"pharmacy_id": self.pa, "medicine": "amoxicillin", "in_stock": "yes"}
        self.assertEqual(self.post(admin, "/admin/stock", data).status_code, 302)
        data.update(medicine="Amoxicillin ", in_stock="no")
        self.post(admin, "/admin/stock", data)
        rows = self.rows("SELECT medicine, in_stock FROM stock")
        self.assertEqual([tuple(r) for r in rows], [("Amoxicillin", 0)])
        self.post(admin, "/admin/stock/delete",
                  {"pharmacy_id": self.pa, "medicine": "AMOXICILLIN"})
        self.assertEqual(self.rows("SELECT * FROM stock"), [])

    def test_admin_stock_bad_input_does_not_crash(self):
        admin = self.admin()
        big = "99999999999999999999"
        pharmacy_bad = "Pharmacy not found."
        medicine_bad = "Medicine name must be 1 to 80 characters."
        cases = [
            ("/admin/stock", {"pharmacy_id": "999", "medicine": "X", "in_stock": "yes"}, pharmacy_bad),
            ("/admin/stock", {"pharmacy_id": "abc", "medicine": "X", "in_stock": "yes"}, pharmacy_bad),
            ("/admin/stock", {"pharmacy_id": big, "medicine": "X", "in_stock": "yes"}, pharmacy_bad),
            ("/admin/stock", {"pharmacy_id": "-1", "medicine": "X", "in_stock": "yes"}, pharmacy_bad),
            ("/admin/stock", {"pharmacy_id": self.pa, "medicine": "", "in_stock": "yes"}, medicine_bad),
            ("/admin/stock", {"pharmacy_id": self.pa, "medicine": "X", "in_stock": "maybe"},
             "Choose in stock or out of stock."),
            ("/admin/stock/delete", {"pharmacy_id": "abc", "medicine": "X"}, pharmacy_bad),
            ("/admin/stock/delete", {"pharmacy_id": big, "medicine": "X"}, pharmacy_bad),
            ("/admin/stock/delete", {"pharmacy_id": self.pa, "medicine": ""}, medicine_bad),
        ]
        for url, data, message in cases:
            r = self.post(admin, url, data)
            self.assertEqual(r.status_code, 302, (url, data))
            self.assertIn(message, admin.get("/admin").get_data(as_text=True), (url, data))
        self.assertEqual(self.rows("SELECT * FROM stock"), [])

    def test_xss_in_pharmacy_name_username_and_flash(self):
        admin = self.admin()
        base = admin.get("/admin").get_data(as_text=True).count("<script")
        self.post(admin, "/admin/pharmacies",
                  {"name": XSS, "area": XSS, "username": "<script>u"})
        page = admin.get("/admin").get_data(as_text=True)  # has the flashed text
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn(XSS, page)
        self.assertNotIn("<script>u", page)
        self.assertEqual(page.count("<script"), base)
        # And later, in the pharmacy list and the drop-down, without the flash.
        page = admin.get("/admin").get_data(as_text=True)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn(XSS, page)
        self.assertNotIn("<script>u", page)
        self.assertEqual(page.count("<script"), base)

    def test_admin_creates_pharmacy_account(self):
        admin = self.admin()
        r = self.post(admin, "/admin/pharmacies",
                      {"name": "Gamma Pharmacy", "area": "Musanze", "username": "gamma"})
        self.assertEqual(r.status_code, 302)
        page = admin.get("/admin").get_data(as_text=True)
        found = re.search(r"Password: (\w{12})\b", page)
        self.assertIsNotNone(found)
        password = found.group(1)
        # Shown once only.
        self.assertNotIn(password, admin.get("/admin").get_data(as_text=True))
        # The new user can log in and lands on the pharmacy page.
        c = self.app.test_client()
        r = self.post(c, "/login", {"username": "gamma", "password": password})
        self.assertEqual(r.headers["Location"], "/pharmacy")
        # No plain-text copy anywhere in the database.
        stored = self.rows("SELECT password_hash FROM users WHERE username='gamma'")[0][0]
        self.assertNotEqual(stored, password)
        with open(self.db_path, "rb") as f:
            self.assertNotIn(password.encode(), f.read())

    def test_admin_resets_pharmacy_password(self):
        admin = self.admin()
        url = "/admin/pharmacies/%d/reset-password" % self.pa
        r = self.post(admin, url)
        self.assertEqual(r.status_code, 302)
        page = admin.get("/admin").get_data(as_text=True)
        found = re.search(r"Password: (\w{12})\b", page)
        self.assertIsNotNone(found)
        password = found.group(1)
        # Shown once only.
        self.assertNotIn(password, admin.get("/admin").get_data(as_text=True))
        # New password works, old one does not.
        c = self.app.test_client()
        r = self.post(c, "/login", {"username": "Ann", "password": "annpass123"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Wrong username or password.", r.get_data(as_text=True))
        r = self.post(c, "/login", {"username": "Ann", "password": password})
        self.assertEqual(r.headers["Location"], "/pharmacy")
        # The other pharmacy is untouched; nothing in plain text on disk.
        self.ben()
        with open(self.db_path, "rb") as f:
            self.assertNotIn(password.encode(), f.read())

    def test_reset_password_needs_admin_and_csrf(self):
        url = "/admin/pharmacies/%d/reset-password" % self.pa
        r = self.post(self.ann(), url)
        self.assertEqual(r.status_code, 403)
        r = self.post(self.app.test_client(), url)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        r = self.post(self.admin(), url, token=False)
        self.assertEqual(r.status_code, 400)
        self.ann()  # old password still works after all the refusals
        self.login("Ann", "annpass123")

    def test_reset_password_bad_pharmacy(self):
        conn = db.connect(self.db_path)
        no_user = db.create_pharmacy(conn, "Lonely Pharmacy", "")
        conn.close()
        admin = self.admin()
        for pid in ("999", "99999999999999999999", str(no_user)):
            r = self.post(admin, "/admin/pharmacies/%s/reset-password" % pid)
            self.assertEqual(r.status_code, 302, pid)
            self.assertIn("no login to reset", admin.get("/admin").get_data(as_text=True), pid)

    def test_admin_create_pharmacy_errors_leave_nothing_behind(self):
        admin = self.admin()
        # Username already taken: no half-created pharmacy is left over.
        self.post(admin, "/admin/pharmacies",
                  {"name": "Gamma Pharmacy", "area": "x", "username": "ann"})
        self.assertIn("already taken", admin.get("/admin").get_data(as_text=True))
        names = [r[0] for r in self.rows("SELECT name FROM pharmacies")]
        self.assertNotIn("Gamma Pharmacy", names)
        # Duplicate pharmacy name.
        self.post(admin, "/admin/pharmacies",
                  {"name": "alpha pharmacy", "area": "x", "username": "newone"})
        self.assertEqual(self.rows("SELECT * FROM users WHERE username='newone'"), [])


class PasswordTests(ServerTest):
    def test_change_password(self):
        ann = self.ann()
        r = self.post(ann, "/account/password",
                      {"current_password": "wrong-one", "new_password": "brandnew123"})
        self.assertEqual(r.status_code, 400)
        # The password did not change yet.
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        self.assertIsNotNone(db.check_login(conn, "Ann", "annpass123"))
        r = self.post(ann, "/account/password",
                      {"current_password": "annpass123", "new_password": "short"})
        self.assertEqual(r.status_code, 400)
        r = self.post(ann, "/account/password",
                      {"current_password": "annpass123", "new_password": "brandnew123"})
        self.assertEqual(r.status_code, 302)
        c = self.app.test_client()
        self.assertEqual(self.post(c, "/login", {"username": "Ann",
                         "password": "annpass123"}).status_code, 200)
        self.assertEqual(self.post(c, "/login", {"username": "Ann",
                         "password": "brandnew123"}).status_code, 302)

    def test_password_page_needs_login(self):
        r = self.app.test_client().get("/account/password")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.admin().get("/account/password").status_code, 200)


class CommandTests(ServerTest):
    def test_create_admin_command(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=["create-admin", "newboss"],
                               input="secretpass\nsecretpass\n")
        self.assertEqual(result.exit_code, 0, result.output)
        conn = db.connect(self.db_path)
        self.assertEqual(db.check_login(conn, "newboss", "secretpass")["role"], "admin")
        conn.close()

    def test_create_admin_rejects_short_password(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=["create-admin", "weak"], input="short\nshort\n")
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("at least 8 characters", result.output)
        self.assertEqual(self.rows("SELECT * FROM users WHERE username='weak'"), [])


    # ----- site bar, footer and the two login buttons -----

    def test_public_page_has_both_login_buttons_and_contact_footer(self):
        page = self.app.test_client().get("/").get_data(as_text=True)
        self.assertIn('href="/login?role=pharmacy"', page)
        self.assertIn('href="/login?role=admin"', page)
        self.assertIn("annybenitha1@gmail.com", page)
        self.assertIn("+250790232701", page)
        self.assertIn("Kigali, Rwanda", page)
        self.assertIn("https://wa.me/250790232701", page)

    def test_login_heading_follows_role_but_ignores_junk(self):
        c = self.app.test_client()
        self.assertIn("Admin log in", c.get("/login?role=admin").get_data(as_text=True))
        self.assertIn("Pharmacy log in", c.get("/login?role=pharmacy").get_data(as_text=True))
        junk = c.get("/login?role=%3Cscript%3Ealert(1)%3C/script%3E").get_data(as_text=True)
        self.assertIn("Staff log in", junk)
        self.assertNotIn("alert(1)", junk)

    def test_role_in_url_never_decides_who_you_are(self):
        c = self.app.test_client()
        # A pharmacy logging in through the ADMIN button still lands on the pharmacy page.
        token = re.search(r'name="csrf_token" value="([^"]+)"',
                          c.get("/login?role=admin").get_data(as_text=True)).group(1)
        resp = c.post("/login?role=admin", data={"username": "Ann", "password": "annpass123",
                                                 "csrf_token": token})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/pharmacy"))
        self.assertEqual(self.admin().get("/admin").status_code, 200)

    def test_failed_login_keeps_the_role_heading(self):
        c = self.app.test_client()
        token = re.search(r'name="csrf_token" value="([^"]+)"',
                          c.get("/login?role=pharmacy").get_data(as_text=True)).group(1)
        page = c.post("/login?role=pharmacy", data={"username": "Ann", "password": "wrong-pass",
                                                    "csrf_token": token}).get_data(as_text=True)
        self.assertIn("Wrong username or password.", page)
        self.assertIn("Pharmacy log in", page)

    def test_footer_on_login_and_dashboard_pages_and_nav_only_when_logged_out(self):
        out = self.app.test_client().get("/login").get_data(as_text=True)
        self.assertIn("annybenitha1@gmail.com", out)
        self.assertIn('class="sitenav', out)
        inside = self.admin().get("/admin").get_data(as_text=True)
        self.assertIn("annybenitha1@gmail.com", inside)
        self.assertNotIn('class="sitenav', inside)

    def test_contact_values_are_escaped(self):
        with unittest.mock.patch.dict(server.SITE, {"name": "<b>X</b>", "email": 'a"b@c.d'}):
            page = self.app.test_client().get("/").get_data(as_text=True)
        self.assertNotIn("<b>X</b>", page)
        self.assertNotIn('a"b@c.d', page)


class SecretKeyTests(unittest.TestCase):
    def test_key_created_once_and_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "instance", "secret_key")
            first = server.load_secret_key(path)
            self.assertGreaterEqual(len(first), 32)
            self.assertEqual(server.load_secret_key(path), first)
            self.assertEqual(os.stat(path).st_mode & 0o077, 0)  # owner only

    def test_empty_key_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "secret_key")
            for content in ("", "  \n"):
                with open(path, "w") as f:
                    f.write(content)
                with self.assertRaises(RuntimeError):
                    server.load_secret_key(path)

    def test_two_workers_creating_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "secret_key")

            def other_worker_wins(src, dst):
                with open(dst, "w") as f:
                    f.write("their-key")
                raise FileExistsError

            with mock.patch("server.os.link", side_effect=other_worker_wins):
                self.assertEqual(server.load_secret_key(path), "their-key")
            self.assertEqual(os.listdir(tmp), ["secret_key"])  # temp file removed

    def test_env_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "secret_key")
            os.environ["SECRET_KEY"] = "from-env"
            try:
                self.assertEqual(server.load_secret_key(path), "from-env")
            finally:
                del os.environ["SECRET_KEY"]
            self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
