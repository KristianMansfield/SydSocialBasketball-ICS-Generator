"""Email alerts: signing up, confirming, and checking for fixture changes.

See docs/decisions.md (#5, #7, #8, #13) for the reasoning behind the rules here.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from flask import current_app, has_request_context, render_template, request

from sydsocial_ics.changes import (
    FixtureChange,
    accept_changes,
    diff_fixtures,
    due_changes,
    signature,
)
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
            db.set_pending_changes(slug, None)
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
#
# The order of events for a fixture change (docs/decisions.md, #7 and #13):
#   1. Is it *due*? Only changes to games within ALERT_WINDOW_HOURS are; others
#      wait until their game comes within the window.
#   2. Has it *settled*? A due change must look the same for
#      ALERT_SETTLE_MINUTES (i.e. across two checks) before it is sent, so a
#      draw being edited in several steps produces one email. Skipped when the
#      game is less than SKIP_SETTLE_WITHIN away.
#   3. Is the run *sane*? If it would send more than MAX_ALERT_EMAILS_PER_RUN
#      emails, or most followed teams changed at once, it is more likely a
#      site redesign or a parsing bug than real news: nothing is sent, alerts
#      are paused, and the operator is emailed.
#   4. Each subscriber gets *one* email covering all their teams that changed.

SKIP_SETTLE_WITHIN = timedelta(hours=3)
MIN_TEAMS_FOR_SHARE_CHECK = 4  # the share-of-teams check needs a few teams to mean anything
PAUSED = "alerts_paused"  # db.state key; value says when and why


@dataclass(frozen=True)
class _Ready:
    """A team whose due, settled changes are ready to send."""

    team: Team  # as fetched just now
    baseline: Team
    changes: list[FixtureChange]


def check_fixtures(now: datetime | None = None, *, force: bool = False) -> int:
    """Check every followed team, email subscribers, and delete expired data.

    ``force`` sends even if the circuit breaker would trip (or has tripped),
    and un-pauses alerts. Returns the number of alert emails sent.
    """
    now = now or db.now()
    purged = db.purge_unconfirmed(now - UNCONFIRMED_RETENTION)
    if purged:
        log.info("Deleted %d unconfirmed sign-up(s)", purged)

    paused = db.get_state(PAUSED)
    if paused and not force:
        log.warning(
            "Alerts are paused (%s). Investigate, then run `flask check-fixtures --force`.",
            paused,
        )
        return 0
    if paused:
        db.set_state(PAUSED, None)
        log.info("Alerts resumed")

    cfg = current_app.config
    window = timedelta(hours=float(cfg["ALERT_WINDOW_HOURS"]))
    settle = timedelta(minutes=float(cfg["ALERT_SETTLE_MINUTES"]))

    followed = db.followed_team_slugs()
    ready = [r for slug in followed if (r := _check_team(slug, now, window, settle))]
    if not ready:
        return 0

    messages = _group_by_subscriber(ready)
    if not force and (reason := _breaker_reason(len(messages), len(ready), len(followed))):
        _pause_alerts(reason, now, ready)
        return 0

    sent = 0
    for email, items in messages.items():
        try:
            _send_changes(email, items)
            sent += 1
        except Exception:
            log.exception("Could not email a subscriber about %s",
                          ", ".join(item.team.slug for _, item in items))
    # Record what was sent even if an email failed: retrying would re-send to
    # everyone who did get it.
    for item in ready:
        db.set_baseline(accept_changes(item.baseline, item.team, item.changes))
        db.set_pending_changes(item.team.slug, None)
    return sent


def _check_team(slug: str, now: datetime, window: timedelta, settle: timedelta) -> _Ready | None:
    try:
        fresh = get_team(slug, refresh=True)
    except (TeamNotFound, SiteUnavailable) as exc:
        log.warning("Skipping %s: could not fetch it (%s)", slug, exc)
        return None

    if season_over(fresh, now):
        removed = db.delete_team_subscriptions(slug)
        log.info("%s: season over; deleted %d subscription(s)", slug, removed)
        return None

    previous = db.baseline(slug)
    if previous is None:
        db.set_baseline(fresh)
        return None
    if previous.games and not fresh.games:
        # More likely a glitch on the site than every game being cancelled.
        log.warning("Skipping %s: the page now lists no games", slug)
        return None

    due = due_changes(diff_fixtures(previous, fresh, now), now, window)
    if not due:
        db.set_pending_changes(slug, None)
        return None

    ready = _Ready(fresh, previous, due)
    if not settle or any(now < g.start <= now + SKIP_SETTLE_WITHIN for c in due for g in c.games()):
        return ready  # no time to wait

    sig = signature(due)
    pending = db.pending_changes(slug)
    if pending is None or pending[0] != sig:
        db.set_pending_changes(slug, sig, now)
        log.info("%s: %d change(s) seen; waiting for them to settle", slug, len(due))
        return None
    if now - pending[1] < settle:
        return None
    return ready


def season_over(team: Team, now: datetime) -> bool:
    """True once a team's last listed game is more than SEASON_OVER_AFTER ago."""
    return bool(team.games) and max(g.start for g in team.games) < now - SEASON_OVER_AFTER


def _group_by_subscriber(ready: list[_Ready]) -> dict[str, list[tuple]]:
    """{email: [(subscription row, _Ready), ...]}: one email per person."""
    by_email: dict[str, list[tuple]] = {}
    for item in ready:
        for sub in db.confirmed_subscribers(item.team.slug):
            by_email.setdefault(sub["email"], []).append((sub, item))
    return by_email


def _breaker_reason(emails: int, teams_changed: int, teams_followed: int) -> str | None:
    cfg = current_app.config
    limit = int(cfg["MAX_ALERT_EMAILS_PER_RUN"])
    if emails > limit:
        return f"{emails} alert emails in one run (limit {limit})"
    share = float(cfg["MAX_CHANGED_TEAMS_SHARE"])
    if teams_followed >= MIN_TEAMS_FOR_SHARE_CHECK and teams_changed / teams_followed > share:
        return (f"{teams_changed} of {teams_followed} followed teams changed at once "
                f"(limit {share:.0%})")
    return None


def _pause_alerts(reason: str, now: datetime, ready: list[_Ready]) -> None:
    db.set_state(PAUSED, f"{now.isoformat(timespec='minutes')}: {reason}")
    log.error("Pausing fixture alerts: %s", reason)
    body = render_template("emails/paused.txt", reason=reason, ready=ready)
    try:
        send_email(current_app.config["CONTACT_EMAIL"], "Fixture alerts paused", body)
    except Exception:
        log.exception("Could not email the operator about pausing alerts")


def _send_changes(email: str, items: list[tuple]) -> None:
    blocks = []
    for sub, item in items:
        token = tokens.make_token(tokens.UNSUBSCRIBE, sub["id"], email)
        blocks.append({
            "team": item.team,
            "changes": item.changes,
            "team_page_url": external_url("web.team", slug=item.team.slug),
            "unsubscribe_url": external_url("web.unsubscribe", token=token),
            "token": token,
        })

    unsubscribe_all_url = None
    if db.count_subscriptions_for_email(email) > 1:
        unsubscribe_all_url = external_url(
            "web.unsubscribe", token=blocks[0]["token"], scope="all"
        )
    body = render_template(
        "emails/changes.txt",
        blocks=blocks,
        unsubscribe_all_url=unsubscribe_all_url,
        privacy_url=external_url("web.privacy"),
    )
    if len(blocks) == 1:
        subject = f"{blocks[0]['team'].name}: fixture changed"
        header_url = blocks[0]["unsubscribe_url"]
    else:
        subject = "Fixture changes: " + ", ".join(b["team"].name for b in blocks)
        header_url = unsubscribe_all_url
    send_email(email, subject, body, unsubscribe_url=header_url)
