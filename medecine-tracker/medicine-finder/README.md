# Medicine Finder

A small website that tells people which pharmacies have a medicine in stock.

- **Public finder** (`/`): anyone can type a medicine name and see which pharmacies list it, whether it is in stock, and when that was last updated.
- **Pharmacies** log in at `/login` and send notifications ("we have / we are out of this medicine").
- **The admin** reviews each notification and approves or rejects it. Only approved stock is shown to the public.

There is no sign-up. Every account is created by the admin (or, for the first admin, on the command line).

## Requirements

- Python 3 (tested on 3.13)
- SQLite 3.24 or newer (it comes with Python)
- Install the one dependency, Flask:

```
pip install -r requirements.txt
```

## Run it (development)

```
flask --app server run
```

Then open http://127.0.0.1:5000

## Create the first admin

Nobody can log in until an admin exists, and the login page has no sign-up. Run:

```
flask --app server create-admin USERNAME
```

You are asked for a password twice (minimum 8 characters). If you forget the admin password, running the same command with a new username gives you a new admin account.

## How it works

1. The admin logs in and, on `/admin`, adds a pharmacy and its login username. The page shows a one-time password for that login. Write it down and pass it on to the pharmacy. It is not shown again.
2. The pharmacy logs in at `/login` and sends notifications from `/pharmacy`. Users can change their own password at `/account/password`.
3. The admin sees the waiting notifications on `/admin` and approves or rejects each one.
4. Approved notifications become stock. Only stock is visible to the public finder.

If a pharmacy forgets its password, the admin can press "Reset password" next to the pharmacy on `/admin`. A new one-time password is shown.

## Where the data lives

- `instance/medicine.db`: the database (accounts as password hashes, pharmacies, stock, notifications)
- `instance/secret_key`: the key that signs login sessions

Both are git-ignored. Back them up and never commit them.

## Tests

```
python3 -m unittest
node --test
```

## Going live

- `flask run` is a development server. Use a WSGI server such as gunicorn instead, for example `gunicorn server:create_app()`.
- Serve the site over HTTPS and set the environment variable `COOKIE_SECURE=1`, so the login cookie is never sent over plain http.
- Set the `SECRET_KEY` environment variable, or keep `instance/secret_key` safe and stable. If the key changes, everyone is logged out.
- The login lockout (5 wrong passwords for one username in 10 minutes) is counted inside one process. With several worker processes each has its own counter, so the real limit is multiplied.
- The one-time password for a new or reset pharmacy login travels in the signed, but not encrypted, session cookie. That is another reason to use HTTPS.

## Removing a closed pharmacy

The app has no button for this. With the pharmacy's id (see `select id, name from pharmacies;`), run in the `sqlite3` shell on `instance/medicine.db` (replace `7` with the id):

```
PRAGMA foreign_keys = ON;
DELETE FROM stock         WHERE pharmacy_id = 7;
DELETE FROM notifications WHERE pharmacy_id = 7;
DELETE FROM users         WHERE pharmacy_id = 7;
DELETE FROM pharmacies    WHERE id = 7;
```

Stop the server or take a backup first.

## Top bar and contact footer

Every page has a top bar with **Pharmacy login** and **Admin login** buttons. They only change the heading on the login page; who you are always comes from your account, so a pharmacy can never get admin access through the Admin button.

To change the contact details in the footer (email, phone, location, business name), edit `site_config.py` and restart the server.
