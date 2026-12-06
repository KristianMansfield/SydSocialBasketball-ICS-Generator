"""The web app: browse a team's fixture, download or subscribe to it, and sign up
for an email when it changes.

Run it with ``flask --app sydsocial_ics.web run``; see docs/web-app.md.
"""

from __future__ import annotations

import logging
import secrets
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.routing import BaseConverter

from sydsocial_ics.changes import format_start

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    # Signs confirm/unsubscribe links. Required outside debug mode.
    "SECRET_KEY": None,
    # Path to the SQLite database; defaults to <instance folder>/sydsocial.sqlite3.
    "DATABASE": None,
    # How long a fetched team page is reused before fetching it again.
    "CACHE_MINUTES": 15,
    # How often `flask run-scheduler` checks for fixture changes.
    "CHECK_INTERVAL_MINUTES": 30,
    # Number of reverse proxies in front of the app (e.g. 1 for nginx). When
    # set, X-Forwarded-For/-Proto/-Host from that many hops are trusted.
    # Leave at 0 if the app is reachable directly, or clients could spoof them.
    "PROXY_COUNT": 0,
    # Base URL used for links in emails, e.g. "https://fixtures.example.com".
    # Required for `flask check-fixtures`, which runs outside any request.
    "PUBLIC_URL": None,
    # Outgoing mail. With no MAIL_SERVER, emails are written to the log instead.
    "MAIL_SERVER": None,
    "MAIL_PORT": 587,
    "MAIL_SECURITY": "starttls",  # "starttls", "ssl" or "none"
    "MAIL_USERNAME": None,
    "MAIL_PASSWORD": None,
    "MAIL_FROM": "Sydney Social fixtures <fixtures@localhost>",
    # Who runs the site and how to reach them. Shown in every email and page
    # footer: Australia's Spam Act expects messages to identify the sender and
    # how to contact them. CONTACT_EMAIL defaults to the MAIL_FROM address.
    "OPERATOR_NAME": None,
    "CONTACT_EMAIL": None,
}


class SlugConverter(BaseConverter):
    """Matches team slugs such as ``short-kings-13`` (no dots or slashes)."""

    regex = r"[a-z0-9]+(?:-[a-z0-9]+)*"


def _configure_logging() -> None:
    """Show this package's INFO logs (e.g. emails in dev, checker progress).

    Python drops INFO messages unless something configures logging; leave it
    alone if the host (e.g. gunicorn) or the user already has.
    """
    pkg = logging.getLogger("sydsocial_ics")
    if not pkg.handlers and not logging.getLogger().handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        pkg.addHandler(handler)
        pkg.setLevel(logging.INFO)


def create_app(config: dict[str, Any] | None = None) -> Flask:
    """Build the app.

    Settings come from ``DEFAULTS``, then environment variables prefixed with
    ``FLASK_`` (e.g. ``FLASK_SECRET_KEY``), then ``config``.
    """
    _configure_logging()
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(DEFAULTS)
    app.config.from_prefixed_env()
    if config:
        app.config.from_mapping(config)

    if not app.config["DATABASE"]:
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)
        app.config["DATABASE"] = str(Path(app.instance_path) / "sydsocial.sqlite3")

    if not app.config["SECRET_KEY"]:
        if not (app.debug or app.testing):
            raise RuntimeError(
                "Set FLASK_SECRET_KEY to a long random string, e.g. the output of "
                "`python -c 'import secrets; print(secrets.token_urlsafe(32))'`."
            )
        log.warning("No SECRET_KEY set; using a random one. Emailed links break on restart.")
        app.config["SECRET_KEY"] = secrets.token_urlsafe(32)

    if not app.config["CONTACT_EMAIL"]:
        app.config["CONTACT_EMAIL"] = parseaddr(app.config["MAIL_FROM"])[1]
    if app.config["MAIL_SERVER"] and not app.config["OPERATOR_NAME"]:
        raise RuntimeError(
            "Set FLASK_OPERATOR_NAME (your name or organisation) before sending real email: "
            "every message has to say who sent it."
        )

    @app.context_processor
    def operator() -> dict[str, Any]:
        return {
            "operator_name": app.config["OPERATOR_NAME"] or "the site's operator",
            "contact_email": app.config["CONTACT_EMAIL"],
        }

    app.url_map.converters["slug"] = SlugConverter
    app.jinja_env.filters["when"] = format_start
    # Keep {% ... %} lines from leaving blank lines (matters for plain-text emails).
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    if proxies := int(app.config["PROXY_COUNT"]):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies, x_host=proxies)

    from sydsocial_ics.web import commands, db, views

    db.init_app(app)
    app.register_blueprint(views.bp)
    commands.register(app)
    return app
