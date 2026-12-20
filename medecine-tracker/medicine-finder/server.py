"""Flask server for the pharmacy stock site.

Run it with:        flask --app server run
Make the first admin: flask --app server create-admin USERNAME
"""
import hmac
import os
import secrets
import string
import threading
import time
from datetime import date
from functools import wraps

import click
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

import db
from site_config import SITE

# Login throttle: this many failures for one username within this many seconds
# blocks further attempts for that username.
MAX_FAILURES = 5
WINDOW_SECONDS = 600


def load_secret_key(path):
    """Use $SECRET_KEY if set, else a key kept in a file (made on first run)."""
    from_env = os.environ.get("SECRET_KEY")
    if from_env:
        return from_env
    key = read_key_file(path)
    if key is not None:
        return key
    os.makedirs(os.path.dirname(path), exist_ok=True)
    key = secrets.token_hex(32)
    # Write the key to a private temp file, then link it into place. The link
    # is all-or-nothing, so another worker never sees a half-written key, and
    # it fails if another worker got there first (then we use their key).
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # owner only
    with os.fdopen(fd, "w") as f:
        f.write(key)
    try:
        os.link(tmp, path)
    except FileExistsError:
        return read_key_file(path)
    finally:
        os.remove(tmp)
    return key


def read_key_file(path):
    """The key in the file, or None if there is no file. An empty file is an
    error: an empty key would make every session cookie forgeable."""
    try:
        with open(path) as f:
            key = f.read().strip()
    except FileNotFoundError:
        return None
    if not key:
        raise RuntimeError("%s is empty. Delete it and restart to make a new key." % path)
    return key


def create_app(db_path=None, secret_key=None):
    app = Flask(__name__)
    if db_path is None:
        os.makedirs(app.instance_path, exist_ok=True)
        db_path = os.path.join(app.instance_path, "medicine.db")
    app.config["DATABASE"] = db_path
    app.config["SECRET_KEY"] = secret_key or load_secret_key(
        os.path.join(app.instance_path, "secret_key"))
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # Set COOKIE_SECURE=1 once the site is served over HTTPS, so the session
    # cookie is never sent over plain http. (It would break local http use.)
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE") == "1"
    # Forms here are tiny; refuse anything bigger than 16 KB.
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    app.config["MAX_TRACKED_USERNAMES"] = 10000  # login throttle memory cap
    # Clocks that tests can replace.
    app.config["TODAY"] = lambda: date.today().isoformat()
    app.config["NOW"] = time.time

    failures = {}  # lowercased username -> times of recent failed logins
    failures_lock = threading.Lock()  # the server may run several threads

    # ---------- helpers ----------

    def get_db():
        """One database connection per request, closed when it ends."""
        if "db" not in g:
            g.db = db.connect(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def csrf_token():
        """The session's CSRF token (made on first use). Used in every form."""
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.before_request
    def check_csrf():
        """Every POST must carry the session's token, or it is refused."""
        if request.method == "POST":
            sent = request.form.get("csrf_token", "").encode()
            expected = session.get("csrf_token", "").encode()
            if not expected or not hmac.compare_digest(sent, expected):
                abort(400)

    @app.context_processor
    def template_globals():
        return {"csrf_token": csrf_token, "current_user": current_user(), "site": SITE}

    def current_user():
        """The logged-in user's row, or None. Looked up on every request, so a
        deleted user loses access straight away."""
        if "user" not in g:
            g.user = None
            if "user_id" in session:
                g.user = get_db().execute(
                    "SELECT id, username, role, pharmacy_id FROM users WHERE id = ?",
                    (session["user_id"],),
                ).fetchone()
        return g.user

    def login_required(role=None):
        """Protect a route: logged out -> /login, wrong role -> 403.
        role=None means any logged-in user."""
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                user = current_user()
                if user is None:
                    return redirect(url_for("login"))
                if role is not None and user["role"] != role:
                    abort(403)
                return view(*args, **kwargs)
            return wrapped
        return decorator

    def home_for(user):
        return url_for("admin" if user["role"] == "admin" else "pharmacy")

    def parse_in_stock(value):
        if value not in ("yes", "no"):
            raise ValueError("Choose in stock or out of stock.")
        return value == "yes"

    def forget_old_failures():
        """Drop failures older than the window. Call with failures_lock held."""
        cutoff = app.config["NOW"]() - WINDOW_SECONDS
        for name in list(failures):
            failures[name] = [t for t in failures[name] if t > cutoff]
            if not failures[name]:
                del failures[name]

    def is_locked_out(username):
        with failures_lock:
            forget_old_failures()
            return len(failures.get(username, [])) >= MAX_FAILURES

    def record_failure(username):
        with failures_lock:
            forget_old_failures()
            # When too many names are tracked, stop tracking new ones (memory
            # stays bounded); their logins still get the normal password check.
            if (username in failures
                    or len(failures) < app.config["MAX_TRACKED_USERNAMES"]):
                failures.setdefault(username, []).append(app.config["NOW"]())

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Frame-Options"] = "DENY"  # no embedding in other sites
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    # ---------- public ----------

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/search")
    def api_search():
        resp = jsonify(db.search_stock(get_db(), request.args.get("q", "")))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---------- login ----------

    def render_login(**extra):
        """Show the login page. ?role=admin or ?role=pharmacy only changes the
        heading; anything else is ignored. Who you are always comes from the
        account, never from this value."""
        role = request.args.get("role")
        if role not in ("admin", "pharmacy"):
            role = None
        return render_template("login.html", role=role, **extra)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_login()
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if is_locked_out(username):
            return render_login(
                error="Too many attempts. Try again in a few minutes."), 429
        user = db.check_login(get_db(), username, password)
        if user is None:
            record_failure(username)
            return render_login(error="Wrong username or password.")
        with failures_lock:
            failures.pop(username, None)
        session.clear()  # new session: nothing from before login survives
        session["user_id"] = user["id"]
        return redirect(home_for(user))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/account/password", methods=["GET", "POST"])
    @login_required()
    def change_password():
        error = None
        if request.method == "POST":
            user = current_user()
            current = request.form.get("current_password", "")
            if db.check_login(get_db(), user["username"], current) is None:
                error = "Current password is wrong."
            else:
                try:
                    db.change_password(get_db(), user["id"],
                                       request.form.get("new_password", ""))
                except ValueError as e:
                    error = str(e)
            if error is None:
                flash("Password changed.")
                return redirect(home_for(user))
            return render_template("password.html", error=error), 400
        return render_template("password.html")

    # ---------- pharmacy ----------

    @app.route("/pharmacy", methods=["GET", "POST"])
    @login_required("pharmacy")
    def pharmacy():
        # The pharmacy always comes from the session, never from the form.
        pharmacy_id = current_user()["pharmacy_id"]
        error = None
        if request.method == "POST":
            try:
                db.submit_notification(
                    get_db(), pharmacy_id,
                    request.form.get("medicine", ""),
                    parse_in_stock(request.form.get("in_stock", "")))
            except ValueError as e:
                error = str(e)
            else:
                flash("Sent. The admin will review it before customers see it.")
                return redirect(url_for("pharmacy"))
        page = render_template(
            "pharmacy.html", error=error,
            notifications=db.notifications_for(get_db(), pharmacy_id))
        return (page, 400) if error else page

    # ---------- admin ----------

    @app.get("/admin")
    @login_required("admin")
    def admin():
        conn = get_db()
        return render_template(
            "admin.html",
            pending=db.pending_notifications(conn),
            stock=db.stock_by_pharmacy(conn),
            pharmacies=db.list_pharmacies(conn))

    def decide(nid, approve):
        try:
            db.decide_notification(get_db(), nid, approve, app.config["TODAY"]())
        except ValueError as e:
            flash(str(e))
        return redirect(url_for("admin"))

    @app.post("/admin/notifications/<int:nid>/approve")
    @login_required("admin")
    def approve(nid):
        return decide(nid, True)

    @app.post("/admin/notifications/<int:nid>/reject")
    @login_required("admin")
    def reject(nid):
        return decide(nid, False)

    def form_pharmacy_id():
        """The pharmacy chosen in an admin form; ValueError if it is not real."""
        try:
            pid = int(request.form.get("pharmacy_id", ""))
        except ValueError:
            pid = None
        if pid not in [p["id"] for p in db.list_pharmacies(get_db())]:
            raise ValueError("Pharmacy not found.")
        return pid

    @app.post("/admin/stock")
    @login_required("admin")
    def admin_stock():
        try:
            db.set_stock(get_db(), form_pharmacy_id(),
                         request.form.get("medicine", ""),
                         parse_in_stock(request.form.get("in_stock", "")),
                         app.config["TODAY"]())
            flash("Stock saved.")
        except ValueError as e:
            flash(str(e))
        return redirect(url_for("admin"))

    @app.post("/admin/stock/delete")
    @login_required("admin")
    def admin_stock_delete():
        try:
            db.delete_stock(get_db(), form_pharmacy_id(),
                            request.form.get("medicine", ""))
            flash("Stock removed.")
        except ValueError as e:
            flash(str(e))
        return redirect(url_for("admin"))

    def new_password():
        """12 random letters and digits; shown once, only the hash is stored."""
        alphabet = string.ascii_letters + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(12))

    @app.post("/admin/pharmacies")
    @login_required("admin")
    def admin_pharmacies():
        conn = get_db()
        name = request.form.get("name", "")
        username = request.form.get("username", "")
        password = new_password()
        try:
            pid = db.create_pharmacy(conn, name, request.form.get("area", ""))
            try:
                db.create_user(conn, username, password, "pharmacy", pid)
            except ValueError:
                db.delete_pharmacy(conn, pid)  # undo, so nothing is half made
                raise
        except ValueError as e:
            flash(str(e))
        else:
            flash("Account created for %s. Username: %s  Password: %s  "
                  "(shown once, write it down now)"
                  % (name.strip(), username.strip(), password))
        return redirect(url_for("admin"))

    @app.post("/admin/pharmacies/<int:pid>/reset-password")
    @login_required("admin")
    def admin_reset_password(pid):
        conn = get_db()
        user = db.pharmacy_user(conn, pid)
        if user is None:
            flash("That pharmacy has no login to reset.")
            return redirect(url_for("admin"))
        password = new_password()
        db.change_password(conn, user["id"], password)
        flash("New password for %s. Username: %s  Password: %s  "
              "(shown once, write it down now)"
              % (user["username"], user["username"], password))
        return redirect(url_for("admin"))

    # ---------- command line ----------

    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        """Create an admin account. The password is asked for (hidden)."""
        password = click.prompt("Password", hide_input=True,
                                confirmation_prompt=True)
        try:
            db.create_user(get_db(), username, password, "admin")
        except ValueError as e:
            raise click.ClickException(str(e))
        click.echo("Admin %s created." % username)

    return app
