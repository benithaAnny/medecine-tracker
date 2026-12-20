"""Tests for db.py. Run with: python3 -m unittest test_db -v"""
import unittest

import db


class Base(unittest.TestCase):
    def setUp(self):
        # A fresh in-memory database for every test.
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.a = db.create_pharmacy(self.conn, "Alpha Pharmacy", "Kigali")
        self.b = db.create_pharmacy(self.conn, "Beta Pharmacy", "Huye")


class MedicineNameTests(unittest.TestCase):
    def test_clean_medicine(self):
        self.assertEqual(db.clean_medicine("  Amoxi   cillin "), "Amoxi cillin")
        for bad in ("", "   ", "x" * 81):
            with self.assertRaises(ValueError):
                db.clean_medicine(bad)


class UserTests(Base):
    def test_create_user_rules(self):
        db.create_user(self.conn, "Sam", "password1", "admin")
        bad_calls = [
            ("sam", "password1", "admin", None),         # duplicate, other case
            ("new", "short", "admin", None),             # password too short
            ("new", "password1", "boss", None),          # unknown role
            ("new", "password1", "pharmacy", None),      # pharmacy needs an id
            ("  ", "password1", "admin", None),          # empty username
        ]
        for username, pw, role, pid in bad_calls:
            with self.assertRaises(ValueError, msg=(username, role)):
                db.create_user(self.conn, username, pw, role, pid)

    def test_login(self):
        db.create_user(self.conn, "Sam", "password1", "pharmacy", self.a)
        row = db.check_login(self.conn, "sam", "password1")
        self.assertEqual(row["role"], "pharmacy")
        self.assertEqual(row["pharmacy_id"], self.a)
        self.assertIsNone(db.check_login(self.conn, "Sam", "wrongpass1"))
        self.assertIsNone(db.check_login(self.conn, "nobody", "password1"))
        stored = self.conn.execute("SELECT password_hash FROM users").fetchone()[0]
        self.assertNotEqual(stored, "password1")
        self.assertTrue(stored.startswith(("scrypt:", "pbkdf2:")))


class PasswordTests(Base):
    def test_change_password(self):
        uid = db.create_user(self.conn, "Sam", "password1", "admin")
        with self.assertRaises(ValueError):
            db.change_password(self.conn, uid, "short")
        self.assertIsNotNone(db.check_login(self.conn, "Sam", "password1"))  # unchanged
        db.change_password(self.conn, uid, "newpassword1")
        self.assertIsNone(db.check_login(self.conn, "Sam", "password1"))
        self.assertIsNotNone(db.check_login(self.conn, "Sam", "newpassword1"))


class PharmacyUserTests(Base):
    def test_pharmacy_user_lookup(self):
        pid = db.create_pharmacy(self.conn, "A", "x")
        other = db.create_pharmacy(self.conn, "B", "x")
        db.create_user(self.conn, "boss", "password1", "admin")
        uid = db.create_user(self.conn, "ann", "password1", "pharmacy", pid)
        row = db.pharmacy_user(self.conn, pid)
        self.assertEqual((row["id"], row["username"]), (uid, "ann"))
        self.assertIsNone(db.pharmacy_user(self.conn, other))   # no login
        self.assertIsNone(db.pharmacy_user(self.conn, 10**30))  # out of range
        self.assertIsNone(db.pharmacy_user(self.conn, -1))


class PharmacyTests(Base):
    def test_pharmacy_rules_and_order(self):
        with self.assertRaises(ValueError):
            db.create_pharmacy(self.conn, "  ", "x")
        with self.assertRaises(ValueError):
            db.create_pharmacy(self.conn, "alpha pharmacy", "x")
        names = [p["name"] for p in db.list_pharmacies(self.conn)]
        self.assertEqual(names, ["Alpha Pharmacy", "Beta Pharmacy"])


class StockTests(Base):
    def test_approve_adds_stock_once(self):
        nid = db.submit_notification(self.conn, self.a, "Amoxicillin", True)
        self.assertEqual(len(db.pending_notifications(self.conn)), 1)
        db.decide_notification(self.conn, nid, True, "2026-12-13")
        rows = db.stock_by_pharmacy(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["updated"], "2026-12-13")
        with self.assertRaises(ValueError):
            db.decide_notification(self.conn, nid, True, "2026-12-14")
        with self.assertRaises(ValueError):
            db.decide_notification(self.conn, nid, False, "2026-12-14")
        # The second attempt changed nothing.
        self.assertEqual(db.stock_by_pharmacy(self.conn)[0]["updated"], "2026-12-13")

    def test_decide_unknown_notification(self):
        with self.assertRaises(ValueError):
            db.decide_notification(self.conn, 999, True, "2026-12-13")

    def test_reject_adds_nothing(self):
        nid = db.submit_notification(self.conn, self.a, "Amoxicillin", True)
        db.decide_notification(self.conn, nid, False, "2026-12-13")
        self.assertEqual(db.stock_by_pharmacy(self.conn), [])
        self.assertEqual(db.pending_notifications(self.conn), [])

    def test_set_stock_case_insensitive(self):
        db.set_stock(self.conn, self.a, "amoxicillin", True, "2026-12-01")
        db.set_stock(self.conn, self.a, "Amoxicillin ", False, "2026-12-02")
        rows = db.stock_by_pharmacy(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["medicine"], "Amoxicillin")
        self.assertEqual(rows[0]["in_stock"], 0)

    def test_set_stock_non_ascii_case_insensitive(self):
        db.set_stock(self.conn, self.a, "Éther", True, "2026-12-01")
        db.set_stock(self.conn, self.a, "éther ", False, "2026-12-02")
        rows = db.stock_by_pharmacy(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["medicine"], "éther")  # latest spelling

    def test_stock_sorted_ignoring_case(self):
        db.set_stock(self.conn, self.a, "Zinc", True, "2026-12-01")
        db.set_stock(self.conn, self.a, "amoxicillin", True, "2026-12-01")
        names = [r["medicine"] for r in db.stock_by_pharmacy(self.conn)]
        self.assertEqual(names, ["amoxicillin", "Zinc"])

    def test_delete_stock(self):
        db.set_stock(self.conn, self.a, "Amoxicillin", True, "2026-12-01")
        db.delete_stock(self.conn, self.a, "AMOXICILLIN")
        self.assertEqual(db.stock_by_pharmacy(self.conn), [])


class HugeIdTests(Base):
    """Ids from URLs or forms can be absurdly large: ValueError, never a crash."""
    BIG = 10**20

    def test_huge_ids(self):
        calls = [
            lambda: db.decide_notification(self.conn, self.BIG, True, "2026-12-13"),
            lambda: db.set_stock(self.conn, self.BIG, "X", True, "2026-12-13"),
            lambda: db.delete_stock(self.conn, self.BIG, "X"),
            lambda: db.submit_notification(self.conn, self.BIG, "X", True),
            lambda: db.set_stock(self.conn, 999, "X", True, "2026-12-13"),
            lambda: db.submit_notification(self.conn, 999, "X", True),
        ]
        for call in calls:
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(db.notifications_for(self.conn, self.BIG), [])


class SearchTests(Base):
    def test_search_rules(self):
        db.set_stock(self.conn, self.a, "Amoxicillin 500mg", False, "2026-12-10")
        db.set_stock(self.conn, self.a, "Paracetamol", True, "2026-12-01")
        db.set_stock(self.conn, self.b, "Amoxicillin 250mg", True, "2026-12-05")
        db.set_stock(self.conn, self.b, "Amoxicillin 500mg", True, "2026-12-09")

        # Capitals and spaces in the query are ignored.
        hits = db.search_stock(self.conn, "  AMOXI ")
        self.assertEqual(len(hits), 3)
        # In stock first, then newest; the out-of-stock one is last.
        self.assertEqual([h["updated"] for h in hits],
                         ["2026-12-09", "2026-12-05", "2026-12-10"])
        self.assertEqual(set(hits[0]), {"name", "area", "medicine", "inStock", "updated"})
        self.assertIs(hits[0]["inStock"], True)
        self.assertIs(hits[-1]["inStock"], False)

        self.assertEqual(db.search_stock(self.conn, ""), [])
        self.assertEqual(db.search_stock(self.conn, "   "), [])
        self.assertEqual(db.search_stock(self.conn, "%"), [])
        self.assertEqual(db.search_stock(self.conn, "_"), [])
        self.assertEqual(db.search_stock(self.conn, "\\"), [])
        self.assertEqual(db.search_stock(self.conn, "'; DROP TABLE stock; --"), [])
        self.assertEqual(len(db.search_stock(self.conn, "paracetamol")), 1)  # table survived

    def test_search_wildcard_matches_literal_percent(self):
        db.set_stock(self.conn, self.a, "100% Cotton", True, "2026-12-01")
        db.set_stock(self.conn, self.a, "Other", True, "2026-12-01")
        self.assertEqual(len(db.search_stock(self.conn, "%")), 1)

    def test_search_non_ascii_case_insensitive(self):
        db.set_stock(self.conn, self.a, "Éther", True, "2026-12-01")
        self.assertEqual(len(db.search_stock(self.conn, "ÉTHER")), 1)
        self.assertEqual(len(db.search_stock(self.conn, "éther")), 1)

    def test_search_ties_sorted_by_pharmacy_name(self):
        db.set_stock(self.conn, self.b, "Zinc", True, "2026-12-01")
        db.set_stock(self.conn, self.a, "Zinc", True, "2026-12-01")
        names = [h["name"] for h in db.search_stock(self.conn, "zinc")]
        self.assertEqual(names, ["Alpha Pharmacy", "Beta Pharmacy"])


class NotificationTests(Base):
    def test_notifications_for_is_private(self):
        na = db.submit_notification(self.conn, self.a, "Amoxicillin", True)
        nb = db.submit_notification(self.conn, self.b, "Ibuprofen", False)
        ids_a = [n["id"] for n in db.notifications_for(self.conn, self.a)]
        self.assertEqual(ids_a, [na])
        self.assertNotIn(nb, ids_a)

    def test_pending_has_pharmacy_name(self):
        db.submit_notification(self.conn, self.a, "  Amoxicillin  ", True)
        row = db.pending_notifications(self.conn)[0]
        self.assertEqual(row["pharmacy_name"], "Alpha Pharmacy")
        self.assertEqual(row["medicine"], "Amoxicillin")


if __name__ == "__main__":
    unittest.main()
