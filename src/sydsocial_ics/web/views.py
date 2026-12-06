"""Pages and endpoints. See docs/web-app.md for the list of routes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, abort, redirect, render_template, request, url_for

from sydsocial_ics.ical import build_calendar
from sydsocial_ics.models import slugify
from sydsocial_ics.scraper import parse_team_slug
from sydsocial_ics.web import alerts, db, tokens
from sydsocial_ics.web.teams import SiteUnavailable, TeamNotFound, get_team

bp = Blueprint("web", __name__)


@bp.errorhandler(TeamNotFound)
def team_not_found(_exc):
    return render_template(
        "message.html",
        title="Team not found",
        message="There's no team page with a schedule at that address. "
        "Check the link on sydneysocialbasketball.com.au and try again.",
    ), 404


@bp.errorhandler(SiteUnavailable)
def site_unavailable(_exc):
    return render_template(
        "message.html",
        title="Can't reach Sydney Social Basketball",
        message="Their website didn't respond. Please try again in a few minutes.",
    ), 503


@bp.get("/")
def index():
    error = None
    if (pasted := request.args.get("team", "").strip()):
        if (slug := parse_team_slug(pasted)) is not None:
            return redirect(url_for("web.team", slug=slug))
        error = "That doesn't look like a team page link. It should look like the example below."
    return render_template("index.html", error=error, pasted=pasted), 400 if error else 200


@bp.get("/team/<slug:slug>")
def team(slug: str):
    team = get_team(slug)
    # Treat a game as upcoming until an hour after it starts.
    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    calendar_url = alerts.external_url("web.calendar", slug=slug)
    return render_template(
        "team.html",
        team=team,
        upcoming=[g for g in team.games if g.start > cutoff],
        played=[g for g in team.games if g.start <= cutoff],
        calendar_url=calendar_url,
        webcal_url="webcal://" + calendar_url.split("://", 1)[1],
    )


@bp.get("/team/<slug:slug>.ics")
def calendar(slug: str):
    """The team's calendar. Calendar apps subscribe to this URL directly."""
    team = get_team(slug)
    response = Response(build_calendar([team]).to_ical(), mimetype="text/calendar")
    response.charset = "utf-8"
    if "download" in request.args:
        filename = f"{slugify(team.name) or slug}.ics"
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@bp.route("/team/<slug:slug>/alerts", methods=["GET", "POST"])
def alerts_signup(slug: str):
    team = get_team(slug)
    if request.method == "GET":
        return render_template("alerts.html", team=team)

    if request.form.get("website"):  # honeypot: humans never see this field
        return render_template("check_inbox.html", team=team)

    email = alerts.normalise_email(request.form.get("email", ""))
    if email is None:
        return render_template(
            "alerts.html", team=team, error="Please enter a valid email address.",
            email=request.form.get("email", ""),
        ), 400

    alerts.request_alerts(email, team)
    return render_template("check_inbox.html", team=team)


@bp.route("/confirm/<token>", methods=["GET", "POST"])
def confirm(token: str):
    # GET only shows a button: mail scanners that open links must not confirm.
    sub = alerts.subscription_for_token(tokens.CONFIRM, token)
    if sub is None:
        return _invalid_link()
    team = _team_or_slug(sub["team_slug"])
    if request.method == "POST" or sub["confirmed_at"]:
        alerts.confirm(sub["id"])
        return render_template(
            "message.html",
            title="You're signed up",
            message=f"We'll email {sub['email']} if the fixture for {team['name']} changes. "
            "Every email has a link to stop them.",
            link=(url_for("web.team", slug=sub["team_slug"]), "Back to the fixture"),
        )
    return render_template(
        "message.html",
        title="Confirm fixture alerts",
        message=f"Email {sub['email']} when the fixture for {team['name']} changes?",
        button="Yes, send me alerts",
    )


@bp.route("/unsubscribe/<token>", methods=["GET", "POST"])
def unsubscribe(token: str):
    # GET only asks; POST does the work. Mail apps' one-click unsubscribe
    # (RFC 8058) POSTs without a scope, which stops just this team.
    if tokens.read_token(tokens.UNSUBSCRIBE, token) is None:
        return _invalid_link()
    sub = alerts.subscription_for_token(tokens.UNSUBSCRIBE, token)
    if sub is None:  # a genuine link, but already unsubscribed
        return render_template(
            "message.html", title="Unsubscribed", message="You won't get any more alerts."
        )
    team = _team_or_slug(sub["team_slug"])
    if request.method == "POST":
        # "Stop all" links carry ?scope=all, which one-click unsubscribe keeps.
        if (request.form.get("scope") or request.args.get("scope")) == "all":
            db.delete_all_for_email(sub["email"])
            message = f"{sub['email']} won't get any more alerts for any team."
        else:
            db.delete_subscription(sub["id"])
            message = f"{sub['email']} won't get any more alerts for {team['name']}."
        return render_template("message.html", title="Unsubscribed", message=message)
    return render_template(
        "unsubscribe.html",
        email=sub["email"],
        team_name=team["name"],
        other_teams=db.count_subscriptions_for_email(sub["email"]) - 1,
    )


@bp.get("/healthz")
def healthz():
    """For Docker's health check: the app is up and can reach its database."""
    db.ping()
    return {"status": "ok"}


@bp.get("/privacy")
def privacy():
    return render_template("privacy.html")


def _invalid_link():
    return render_template(
        "message.html",
        title="This link doesn't work any more",
        message="It may have expired or already been used. You can sign up again from "
        "your team's page.",
        link=(url_for("web.index"), "Find your team"),
    ), 404


def _team_or_slug(slug: str) -> dict[str, str]:
    """Just enough about a team for a message, without failing if the site is down."""
    team = db.cached_team(slug)
    return {"name": team.name if team else slug, "slug": slug}
