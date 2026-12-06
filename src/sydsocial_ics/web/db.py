"""SQLite storage. All SQL in the web app lives here.

Two tables:

``teams``
    One row per team someone has looked at. ``data`` is the latest fetch,
    used as a short-lived cache. ``baseline`` is the fixture subscribers were
    last told about; change alerts compare against it (docs/decisions.md, #7).
    ``pending_changes``/``pending_since`` hold changes waiting to settle
    before they are emailed (#13).

``subscriptions``
    One row per (email, team). ``confirmed_at`` stays NULL until the person
    clicks the link in the confirmation email. Unsubscribing deletes the row,
    and so does the retention clean-up in ``alerts.check_fixtures``
    (unconfirmed after 7 days; everyone, once the team's season is over).

``state``
    Small key/value settings the service keeps for itself, e.g. whether the
    alert circuit breaker has tripped (#13).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from flask import Flask, current_app, g

from sydsocial_ics.models import Team

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
    slug        TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    fetched_at  TEXT NOT NULL,
    baseline    TEXT,
    baseline_at TEXT,
    pending_changes TEXT,
    pending_since   TEXT
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id              INTEGER PRIMARY KEY,
    email           TEXT NOT NULL,
    team_slug       TEXT NOT NULL REFERENCES teams (slug),
    created_at      TEXT NOT NULL,
    confirm_sent_at TEXT,
    confirmed_at    TEXT,
    UNIQUE (email, team_slug)
);

CREATE TABLE IF NOT EXISTS state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Columns added after the first release, for databases created before them.
MIGRATIONS = [
    ("teams", "pending_changes", "TEXT"),
    ("teams", "pending_since", "TEXT"),
]


def init_app(app: Flask) -> None:
    app.teardown_appcontext(_close)
    with app.app_context():
        conn = get_db()
        # WAL lets the web workers read while the scheduler writes (they run
        # in separate containers sharing the database file).
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, kind in MIGRATIONS:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            except sqlite3.OperationalError as exc:
                # Another gunicorn worker starting at the same moment got there first.
                if "duplicate column" not in str(exc):
                    raise


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        # Wait up to 10s for another process's write to finish instead of failing.
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def _close(_exc: BaseException | None = None) -> None:
    if (conn := g.pop("db", None)) is not None:
        conn.close()


def now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


# --- teams -------------------------------------------------------------------


def cached_team(slug: str, max_age: timedelta | None = None) -> Team | None:
    """The cached fetch of ``slug``, if any (and no older than ``max_age``)."""
    row = get_db().execute("SELECT data, fetched_at FROM teams WHERE slug = ?", (slug,)).fetchone()
    if row is None:
        return None
    if max_age is not None and now() - datetime.fromisoformat(row["fetched_at"]) > max_age:
        return None
    return Team.from_dict(json.loads(row["data"]))


def save_team(team: Team) -> None:
    with get_db() as conn:
        conn.execute(
            """INSERT INTO teams (slug, data, fetched_at) VALUES (?, ?, ?)
               ON CONFLICT (slug) DO UPDATE SET data = excluded.data,
                                                fetched_at = excluded.fetched_at""",
            (team.slug, json.dumps(team.to_dict()), _ts(now())),
        )


def baseline(slug: str) -> Team | None:
    row = get_db().execute("SELECT baseline FROM teams WHERE slug = ?", (slug,)).fetchone()
    if row is None or row["baseline"] is None:
        return None
    return Team.from_dict(json.loads(row["baseline"]))


def set_baseline(team: Team) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE teams SET baseline = ?, baseline_at = ? WHERE slug = ?",
            (json.dumps(team.to_dict()), _ts(now()), team.slug),
        )


def followed_team_slugs() -> list[str]:
    """Teams with at least one confirmed subscriber."""
    rows = get_db().execute(
        """SELECT DISTINCT team_slug FROM subscriptions
           WHERE confirmed_at IS NOT NULL ORDER BY team_slug"""
    )
    return [row["team_slug"] for row in rows]


# --- subscriptions -----------------------------------------------------------


def get_subscription(sub_id: int) -> sqlite3.Row | None:
    return get_db().execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()


def find_subscription(email: str, slug: str) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT * FROM subscriptions WHERE email = ? AND team_slug = ?", (email, slug)
    ).fetchone()


def create_subscription(email: str, slug: str) -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO subscriptions (email, team_slug, created_at) VALUES (?, ?, ?)",
            (email, slug, _ts(now())),
        )
    return cur.lastrowid


def confirmations_sent_since(email: str, since: datetime) -> int:
    """How many confirmation emails went to ``email`` (for any team) since ``since``."""
    row = get_db().execute(
        "SELECT COUNT(*) FROM subscriptions WHERE email = ? AND confirm_sent_at >= ?",
        (email, _ts(since)),
    ).fetchone()
    return row[0]


def mark_confirmation_sent(sub_id: int) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE subscriptions SET confirm_sent_at = ? WHERE id = ?", (_ts(now()), sub_id)
        )


def confirm_subscription(sub_id: int) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE subscriptions SET confirmed_at = ? WHERE id = ? AND confirmed_at IS NULL",
            (_ts(now()), sub_id),
        )


def count_confirmed(slug: str) -> int:
    row = get_db().execute(
        "SELECT COUNT(*) FROM subscriptions WHERE team_slug = ? AND confirmed_at IS NOT NULL",
        (slug,),
    ).fetchone()
    return row[0]


def confirmed_subscribers(slug: str) -> list[sqlite3.Row]:
    return get_db().execute(
        """SELECT * FROM subscriptions
           WHERE team_slug = ? AND confirmed_at IS NOT NULL ORDER BY id""",
        (slug,),
    ).fetchall()


def delete_subscription(sub_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))


def delete_all_for_email(email: str) -> int:
    """Remove every subscription for ``email``; returns how many there were."""
    with get_db() as conn:
        return conn.execute("DELETE FROM subscriptions WHERE email = ?", (email,)).rowcount


def delete_team_subscriptions(slug: str) -> int:
    with get_db() as conn:
        return conn.execute("DELETE FROM subscriptions WHERE team_slug = ?", (slug,)).rowcount


def purge_unconfirmed(created_before: datetime) -> int:
    """Delete sign-ups never confirmed, created before ``created_before``."""
    with get_db() as conn:
        return conn.execute(
            "DELETE FROM subscriptions WHERE confirmed_at IS NULL AND created_at < ?",
            (_ts(created_before),),
        ).rowcount


def count_subscriptions_for_email(email: str) -> int:
    row = get_db().execute(
        "SELECT COUNT(*) FROM subscriptions WHERE email = ?", (email,)
    ).fetchone()
    return row[0]


def backup(destination: str) -> None:
    """Copy the database to ``destination`` safely while the app is running."""
    with sqlite3.connect(destination) as target:
        get_db().backup(target)
    target.close()


def ping() -> None:
    get_db().execute("SELECT 1").fetchone()


def subscriptions_for_email(email: str) -> list[sqlite3.Row]:
    return get_db().execute(
        "SELECT * FROM subscriptions WHERE email = ? ORDER BY id", (email,)
    ).fetchall()



# --- changes waiting to settle -------------------------------------------------


def pending_changes(slug: str) -> tuple[str, datetime] | None:
    """The (signature, first seen) of changes waiting to settle, if any."""
    row = get_db().execute(
        "SELECT pending_changes, pending_since FROM teams WHERE slug = ?", (slug,)
    ).fetchone()
    if row is None or row["pending_changes"] is None:
        return None
    return row["pending_changes"], datetime.fromisoformat(row["pending_since"])


def set_pending_changes(slug: str, signature: str | None, since: datetime | None = None) -> None:
    """Record changes waiting to settle, or clear them with ``signature=None``."""
    with get_db() as conn:
        conn.execute(
            "UPDATE teams SET pending_changes = ?, pending_since = ? WHERE slug = ?",
            (signature, _ts(since) if signature else None, slug),
        )


# --- service state --------------------------------------------------------------


def get_state(key: str) -> str | None:
    row = get_db().execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_state(key: str, value: str | None) -> None:
    with get_db() as conn:
        if value is None:
            conn.execute("DELETE FROM state WHERE key = ?", (key,))
        else:
            conn.execute(
                """INSERT INTO state (key, value) VALUES (?, ?)
                   ON CONFLICT (key) DO UPDATE SET value = excluded.value""",
                (key, value),
            )
