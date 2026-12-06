"""Email alerts: signing up, confirming, and checking for fixture changes.

See docs/decisions.md (#5, #7, #8) for the reasoning behind the rules here.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

import click
from flask import current_app, has_request_context, render_template, request
from flask.cli import with_appcontext

from sydsocial_ics.changes import FixtureChange, diff_fixtures
from sydsocial_ics.models import Team
from sydsocial_ics.web import db, tokens
from sydsocial_ics.web.mail import send_email
from sydsocial_ics.web.teams import SiteUnavailable, TeamNotFound, get_team

log = logging.getLogger(__name__)

# Deliberately loose: the confirmation email is the real check. No whitespace
# means no newlines, so the address can't inject email headers.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RESEND_AFTER = timedelta(hours=1)  # per email + team
DAILY_CONFIRMATION_LIMIT = 5  # per email, across all teams
# Retention (docs/compliance.md): unconfirmed sign-ups are deleted once their
# confirmation link has expired, and everyone's subscription to a team is
# deleted this long after its last game.
UNCONFIRMED_RETENTION = timedelta(days=7)
SEASON_OVER_AFTER = timedelta(days=14)


def normalise_email(raw: str) -> str | None:
    email = raw.strip().lower()
    return email if len(email) <= 254 and _EMAIL.fullmatch(email) else None


def external_url(endpoint: str, **values) -> str:
    """An absolute URL for ``endpoint``, usable in emails.

    Built from PUBLIC_URL when set (needed behind a proxy and outside requests),
    otherwise from the current request's host.
    """
    base = current_app.config["PUBLIC_URL"]
    if not base:
        if not has_request_context():
            raise RuntimeError("Set FLASK_PUBLIC_URL so emails can link back to the site.")
        base = request.host_url
    path = current_app.url_map.bind("localhost").build(endpoint, values)
    return base.rstrip("/") + path


# --- signing up --------------------------------------------------------------


def request_alerts(email: str, team: Team) -> None:
    """Start a signup: send a confirmation email unless that would be spammy.

    The caller shows the same "check your inbox" message whatever happens
    here, so the form never reveals whether an address is already signed up.
    """
    sub = db.find_subscription(email, team.slug)
    if sub is not None and sub["confirmed_at"]:
        return  # already receiving alerts
    if sub is not None and sub["confirm_sent_at"]:
        last_sent = datetime.fromisoformat(sub["confirm_sent_at"])
        if db.now() - last_sent < RESEND_AFTER:
            return
    if db.confirmations_sent_since(email, db.now() - timedelta(days=1)) >= DAILY_CONFIRMATION_LIMIT:
        log.warning("Daily confirmation limit reached for an address; not sending.")
        return

    sub_id = sub["id"] if sub is not None else db.create_subscription(email, team.slug)
    token = tokens.make_token(tokens.CONFIRM, sub_id, email)
    body = render_template(
        "emails/confirm.txt",
        team=team,
        confirm_url=external_url("web.confirm", token=token),
        team_page_url=external_url("web.team", slug=team.slug),
        privacy_url=external_url("web.privacy"),
    )
    send_email(email, f"Confirm fixture alerts for {team.name}", body)
    db.mark_confirmation_sent(sub_id)


def confirm(sub_id: int) -> None:
    sub = db.get_subscription(sub_id)
    if sub is None or sub["confirmed_at"]:
        return
    slug = sub["team_slug"]
    if db.count_confirmed(slug) == 0:
        # First (or first again) subscriber: changes are counted from now, not
        # from whenever someone last followed this team.
        try:
            db.set_baseline(get_team(slug))
        except (TeamNotFound, SiteUnavailable):
            pass  # the checker sets a baseline on its first successful fetch
    db.confirm_subscription(sub_id)


def subscription_for_token(purpose: str, token: str):
    """The subscription row a link points at, or None if the link is invalid."""
    found = tokens.read_token(purpose, token)
    if found is None:
        return None
    sub = db.get_subscription(found[0])
    return sub if sub is not None and sub["email"] == found[1] else None


# --- checking for changes ----------------------------------------------------


def check_fixtures(now: datetime | None = None) -> int:
    """Check every followed team for changes and email its subscribers.

    Returns the number of alert emails sent.
    """
    now = now or db.now()
    purged = db.purge_unconfirmed(now - UNCONFIRMED_RETENTION)
    if purged:
        log.info("Deleted %d unconfirmed sign-up(s)", purged)

    sent = 0
    for slug in db.followed_team_slugs():
        try:
            fresh = get_team(slug, refresh=True)
        except (TeamNotFound, SiteUnavailable) as exc:
            log.warning("Skipping %s: could not fetch it (%s)", slug, exc)
            continue

        if season_over(fresh, now):
            removed = db.delete_team_subscriptions(slug)
            log.info("%s: season over; deleted %d subscription(s)", slug, removed)
            continue

        previous = db.baseline(slug)
        if previous is None:
            db.set_baseline(fresh)
            continue
        if previous.games and not fresh.games:
            # More likely a glitch on the site than every game being cancelled.
            log.warning("Skipping %s: the page now lists no games", slug)
            continue

        changes = diff_fixtures(previous, fresh, now)
        if changes:
            log.info("%s: %d change(s)", slug, len(changes))
            for sub in db.confirmed_subscribers(slug):
                try:
                    _send_changes(sub, fresh, changes)
                    sent += 1
                except Exception:
                    log.exception("Could not email subscriber %s for %s", sub["id"], slug)
        # Move the baseline on even if an email failed: retrying would re-send
        # to everyone who did get it.
        db.set_baseline(fresh)
    return sent


def season_over(team: Team, now: datetime) -> bool:
    """True once a team's last listed game is more than SEASON_OVER_AFTER ago."""
    return bool(team.games) and max(g.start for g in team.games) < now - SEASON_OVER_AFTER


def _send_changes(sub, team: Team, changes: list[FixtureChange]) -> None:
    unsubscribe_url = external_url(
        "web.unsubscribe", token=tokens.make_token(tokens.UNSUBSCRIBE, sub["id"], sub["email"])
    )
    body = render_template(
        "emails/changes.txt",
        team=team,
        changes=changes,
        team_page_url=external_url("web.team", slug=team.slug),
        unsubscribe_url=unsubscribe_url,
        privacy_url=external_url("web.privacy"),
    )
    subject = f"{team.name}: fixture changed"
    send_email(sub["email"], subject, body, unsubscribe_url=unsubscribe_url)


@click.command("check-fixtures")
@with_appcontext
def check_fixtures_command() -> None:
    """Email subscribers about fixture changes, and delete expired data.

    Run this from cron (or the scheduler container).
    """
    sent = check_fixtures()
    click.echo(f"Sent {sent} alert email(s).")
