"""SQLite data layer for the pharmacy stock site.

Every query uses ? placeholders, never string formatting with user input.
"""
import re
import sqlite3
from datetime import date

from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS pharmacies (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    area TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'pharmacy')),
    pharmacy_id   INTEGER REFERENCES pharmacies(id)
);
CREATE TABLE IF NOT EXISTS stock (
    pharmacy_id INTEGER NOT NULL REFERENCES pharmacies(id),
    medicine    TEXT NOT NULL,          -- spelling as last given
    medicine_key TEXT NOT NULL,         -- casefolded, used for matching
    in_stock    INTEGER NOT NULL,
    updated     TEXT NOT NULL,
    PRIMARY KEY (pharmacy_id, medicine_key)
);
CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY,
    pharmacy_id INTEGER NOT NULL REFERENCES pharmacies(id),
    medicine    TEXT NOT NULL,
    in_stock    INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
    created     TEXT NOT NULL,
    decided     TEXT
);
"""

# Insert a stock row, or update it if the pharmacy already has that medicine.
# The key is the casefolded name, so "Éther" and "éther" are the same medicine
# in any language (SQLite's own lower()/NOCASE only handle plain ASCII).
UPSERT_STOCK = """
INSERT INTO stock (pharmacy_id, medicine, medicine_key, in_stock, updated)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT (pharmacy_id, medicine_key) DO UPDATE SET
    medicine = excluded.medicine,
    in_stock = excluded.in_stock,
    updated  = excluded.updated
"""


# A real hash to check against when the username is unknown, so a failed login
# takes about the same time whether or not the user exists.
DUMMY_HASH = generate_password_hash("not-a-real-password")


def connect(path):
    """Open the database (":memory:" works) and create tables if missing."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


def clean_medicine(text):
    """Trim, collapse inner spaces, and check the length is 1 to 80."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text or len(text) > 80:
        raise ValueError("Medicine name must be 1 to 80 characters.")
    return text


MAX_ID = 2**63 - 1  # largest integer SQLite can store


def _id_in_range(value):
    """True if value is a whole number SQLite can store (else it cannot exist)."""
    return isinstance(value, int) and 0 <= value <= MAX_ID


def _upsert_stock(conn, pharmacy_id, medicine, in_stock, today):
    """Add or update one stock row. `medicine` must already be cleaned."""
    conn.execute(
        UPSERT_STOCK,
        (pharmacy_id, medicine, medicine.casefold(), int(in_stock), today),
    )


# ---------- users ----------

def create_user(conn, username, password, role, pharmacy_id=None):
    username = username.strip()
    if not username:
        raise ValueError("Username is required.")
    if role not in ("admin", "pharmacy"):
        raise ValueError("Role must be admin or pharmacy.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if role == "pharmacy" and pharmacy_id is None:
        raise ValueError("A pharmacy user needs a pharmacy.")
    try:
        with conn:  # commits on success, rolls back on error
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, role, pharmacy_id) "
                "VALUES (?, ?, ?, ?)",
                (username, generate_password_hash(password), role, pharmacy_id),
            )
    except sqlite3.IntegrityError:
        # Duplicate username, or a pharmacy_id that does not exist.
        raise ValueError("Username already taken or pharmacy not found.")
    return cur.lastrowid


def check_login(conn, username, password):
    """Return the user row if the password is right, else None."""
    user = conn.execute(
        "SELECT id, username, role, pharmacy_id, password_hash "
        "FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if user is None:
        check_password_hash(DUMMY_HASH, password)  # same work, result ignored
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return conn.execute(
        "SELECT id, username, role, pharmacy_id FROM users WHERE id = ?",
        (user["id"],),
    ).fetchone()


def change_password(conn, user_id, new_password):
    """Replace a user's password (stored hashed)."""
    if len(new_password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    with conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), user_id),
        )


def pharmacy_user(conn, pharmacy_id):
    """The login row (id, username) of a pharmacy, or None if it has none."""
    if not _id_in_range(pharmacy_id):
        return None
    return conn.execute(
        "SELECT id, username FROM users WHERE pharmacy_id = ? AND role = 'pharmacy' "
        "ORDER BY id LIMIT 1",
        (pharmacy_id,),
    ).fetchone()


# ---------- pharmacies ----------

def create_pharmacy(conn, name, area):
    name = name.strip()
    if not name:
        raise ValueError("Pharmacy name is required.")
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO pharmacies (name, area) VALUES (?, ?)",
                (name, area.strip()),
            )
    except sqlite3.IntegrityError:
        raise ValueError("A pharmacy with that name already exists.")
    return cur.lastrowid


def delete_pharmacy(conn, pharmacy_id):
    """Remove a pharmacy that has no users or stock yet (used to undo a
    half-finished account creation)."""
    with conn:
        conn.execute("DELETE FROM pharmacies WHERE id = ?", (pharmacy_id,))


def list_pharmacies(conn):
    return conn.execute(
        "SELECT id, name, area FROM pharmacies ORDER BY name"
    ).fetchall()


# ---------- notifications ----------

def submit_notification(conn, pharmacy_id, medicine, in_stock):
    """A pharmacy says what it has. Stays 'pending' until the admin decides."""
    medicine = clean_medicine(medicine)
    if not _id_in_range(pharmacy_id):
        raise ValueError("Pharmacy not found.")
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO notifications (pharmacy_id, medicine, in_stock, created) "
                "VALUES (?, ?, ?, ?)",
                (pharmacy_id, medicine, int(in_stock), date.today().isoformat()),
            )
    except sqlite3.IntegrityError:  # no pharmacy with that id
        raise ValueError("Pharmacy not found.")
    return cur.lastrowid


def decide_notification(conn, notification_id, approve, today):
    """Approve (adds or updates stock) or reject a pending notification."""
    if not _id_in_range(notification_id):
        raise ValueError("Notification not found.")
    with conn:
        n = conn.execute(
            "SELECT * FROM notifications WHERE id = ?", (notification_id,)
        ).fetchone()
        if n is None:
            raise ValueError("Notification not found.")
        # The "AND status = 'pending'" makes a second decision change nothing.
        cur = conn.execute(
            "UPDATE notifications SET status = ?, decided = ? "
            "WHERE id = ? AND status = 'pending'",
            ("approved" if approve else "rejected", today, notification_id),
        )
        if cur.rowcount == 0:
            raise ValueError("Notification was already decided.")
        if approve:
            _upsert_stock(conn, n["pharmacy_id"], n["medicine"], n["in_stock"], today)


def pending_notifications(conn):
    """Waiting for the admin, oldest first."""
    return conn.execute(
        "SELECT n.id, n.pharmacy_id, p.name AS pharmacy_name, n.medicine, "
        "       n.in_stock, n.created "
        "FROM notifications n JOIN pharmacies p ON p.id = n.pharmacy_id "
        "WHERE n.status = 'pending' ORDER BY n.id"
    ).fetchall()


def notifications_for(conn, pharmacy_id):
    """One pharmacy's own notifications, newest first."""
    if not _id_in_range(pharmacy_id):
        return []
    return conn.execute(
        "SELECT id, medicine, in_stock, status, created "
        "FROM notifications WHERE pharmacy_id = ? ORDER BY id DESC",
        (pharmacy_id,),
    ).fetchall()


# ---------- stock ----------

def set_stock(conn, pharmacy_id, medicine, in_stock, today):
    medicine = clean_medicine(medicine)
    if not _id_in_range(pharmacy_id):
        raise ValueError("Pharmacy not found.")
    try:
        with conn:
            _upsert_stock(conn, pharmacy_id, medicine, in_stock, today)
    except sqlite3.IntegrityError:  # no pharmacy with that id
        raise ValueError("Pharmacy not found.")


def delete_stock(conn, pharmacy_id, medicine):
    medicine = clean_medicine(medicine)
    if not _id_in_range(pharmacy_id):
        raise ValueError("Pharmacy not found.")
    with conn:
        conn.execute(
            "DELETE FROM stock WHERE pharmacy_id = ? AND medicine_key = ?",
            (pharmacy_id, medicine.casefold()),
        )


def stock_by_pharmacy(conn):
    return conn.execute(
        "SELECT s.pharmacy_id, p.name AS pharmacy_name, s.medicine, "
        "       s.in_stock, s.updated "
        "FROM stock s JOIN pharmacies p ON p.id = s.pharmacy_id "
        "ORDER BY p.name, s.medicine_key"
    ).fetchall()


def search_stock(conn, query):
    """Public search: only rows in `stock` (approved) are ever returned."""
    query = query.strip().casefold()
    if not query:
        return []
    # Escape LIKE wildcards so %, _ and \ in the query match themselves.
    escaped = (query.replace("\\", "\\\\")
                    .replace("%", "\\%")
                    .replace("_", "\\_"))
    rows = conn.execute(
        "SELECT p.name, p.area, s.medicine, s.in_stock, s.updated "
        "FROM stock s JOIN pharmacies p ON p.id = s.pharmacy_id "
        "WHERE s.medicine_key LIKE ? ESCAPE '\\' "
        "ORDER BY s.in_stock DESC, s.updated DESC, p.name",
        ("%" + escaped + "%",),
    ).fetchall()
    return [
        {"name": r["name"], "area": r["area"], "medicine": r["medicine"],
         "inStock": bool(r["in_stock"]), "updated": r["updated"]}
        for r in rows
    ]
