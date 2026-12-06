import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
import requests

from sydsocial_ics.web import create_app, db
from sydsocial_ics.web.alerts import check_fixtures
from sydsocial_ics.web.mail import outbox

SLUG = "short-kings-13"
BEFORE_SEASON = datetime(2026, 9, 1, tzinfo=timezone.utc)


class FakeSite:
    """Stands in for sydneysocialbasketball.com.au."""

    def __init__(self, teams):
        self.teams = {t.slug: t for t in teams}
        self.fetches = 0
        self.down = False

    def fetch_team(self, url, session=None):
        self.fetches += 1
        if self.down:
            raise requests.ConnectionError("site down")
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        if slug not in self.teams:
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError("404", response=response)
        return self.teams[slug]


@pytest.fixture
def site(current_team, monkeypatch):
    fake = FakeSite([current_team])
    monkeypatch.setattr("sydsocial_ics.web.teams.fetch_team", fake.fetch_team)
    return fake


@pytest.fixture
def app(tmp_path, site):
    return create_app({
        "TESTING": True,
        "SECRET_KEY": "test",
        "DATABASE": str(tmp_path / "test.sqlite3"),
        "PUBLIC_URL": "https://fixtures.example",
        "OPERATOR_NAME": "Test Operator",
        "CONTACT_EMAIL": "contact@fixtures.example",
    })


@pytest.fixture
def client(app):
    return app.test_client()


def links(message, path):
    return re.findall(rf"https://fixtures\.example({path}/\S+)", message.get_content())


def subscribe_and_confirm(client, app, email="me@example.com"):
    client.post(f"/team/{SLUG}/alerts", data={"email": email})
    with app.app_context():
        (confirm_path,) = links(outbox()[-1], "/confirm")
    client.post(confirm_path)
    return confirm_path


# --- pages -------------------------------------------------------------------


def test_index(client):
    assert b"Team page link" in client.get("/").data


def test_index_redirects_pasted_url(client):
    r = client.get("/", query_string={"team": f"https://sydneysocialbasketball.com.au/team/{SLUG}/"})
    assert r.status_code == 302
    assert r.headers["Location"] == f"/team/{SLUG}"


def test_index_rejects_other_sites(client, site):
    r = client.get("/", query_string={"team": "https://example.com/team/x/"})
    assert r.status_code == 400
    assert site.fetches == 0


def test_team_page(client):
    r = client.get(f"/team/{SLUG}")
    assert r.status_code == 200
    page = r.data.decode()
    assert "Short Kings" in page
    assert "Would you like me to tell you if the fixture changes?" in page
    assert "webcal://fixtures.example/team/short-kings-13.ics" in page


def test_unknown_team_is_404(client):
    assert client.get("/team/no-such-team").status_code == 404


def test_slugs_with_odd_characters_never_reach_the_site(client, site):
    assert client.get("/team/Short_Kings").status_code == 404
    assert site.fetches == 0


def test_site_down_with_nothing_cached_is_503(client, site):
    site.down = True
    assert client.get(f"/team/{SLUG}").status_code == 503


def test_pages_are_cached(client, site):
    client.get(f"/team/{SLUG}")
    client.get(f"/team/{SLUG}.ics")
    assert site.fetches == 1


def test_stale_cache_used_when_site_down(client, app, site):
    client.get(f"/team/{SLUG}")
    app.config["CACHE_MINUTES"] = 0
    site.down = True
    assert client.get(f"/team/{SLUG}").status_code == 200


def test_calendar_feed(client):
    r = client.get(f"/team/{SLUG}.ics")
    assert r.status_code == 200
    assert r.mimetype == "text/calendar"
    assert b"SUMMARY:Short Kings vs Marks lions" in r.data
    assert "Content-Disposition" not in r.headers  # subscriptions read it inline


def test_calendar_download(client):
    r = client.get(f"/team/{SLUG}.ics?download=1")
    assert r.headers["Content-Disposition"] == 'attachment; filename="short-kings.ics"'


def test_calendar_from_cache_keeps_timezone(client):
    client.get(f"/team/{SLUG}")
    r = client.get(f"/team/{SLUG}.ics")  # served from the SQLite cache
    assert b"DTSTART;TZID=Australia/Sydney:20260913T132000" in r.data


# --- signing up --------------------------------------------------------------


def test_signup_sends_confirmation(client, app):
    r = client.post(f"/team/{SLUG}/alerts", data={"email": " Me@Example.com "})
    assert b"Check your inbox" in r.data
    with app.app_context():
        (msg,) = outbox()
        assert msg["To"] == "me@example.com"
        assert "Short Kings" in msg["Subject"]
        assert len(links(msg, "/confirm")) == 1
        sub = db.find_subscription("me@example.com", SLUG)
        assert sub["confirmed_at"] is None


def test_signup_rejects_bad_email(client, app):
    r = client.post(f"/team/{SLUG}/alerts", data={"email": "not-an-email"})
    assert r.status_code == 400
    assert b"valid email" in r.data
    with app.app_context():
        assert outbox() == []


def test_email_header_injection_rejected(client, app):
    r = client.post(f"/team/{SLUG}/alerts", data={"email": "a@b.com\nBcc: x@y.com"})
    assert r.status_code == 400


def test_honeypot_discards_bots(client, app):
    r = client.post(f"/team/{SLUG}/alerts", data={"email": "me@example.com", "website": "x"})
    assert b"Check your inbox" in r.data
    with app.app_context():
        assert outbox() == []


def test_confirmation_not_resent_within_an_hour(client, app):
    for _ in range(3):
        client.post(f"/team/{SLUG}/alerts", data={"email": "me@example.com"})
    with app.app_context():
        assert len(outbox()) == 1


def test_already_confirmed_gets_no_email_and_same_page(client, app):
    subscribe_and_confirm(client, app)
    r = client.post(f"/team/{SLUG}/alerts", data={"email": "me@example.com"})
    assert b"Check your inbox" in r.data
    with app.app_context():
        assert len(outbox()) == 1


def test_confirm_link_get_does_not_confirm(client, app):
    client.post(f"/team/{SLUG}/alerts", data={"email": "me@example.com"})
    with app.app_context():
        (confirm_path,) = links(outbox()[0], "/confirm")
    r = client.get(confirm_path)
    assert b"Yes, send me alerts" in r.data
    with app.app_context():
        assert db.find_subscription("me@example.com", SLUG)["confirmed_at"] is None

    r = client.post(confirm_path)
    assert b"signed up" in r.data
    with app.app_context():
        assert db.find_subscription("me@example.com", SLUG)["confirmed_at"] is not None
        assert db.baseline(SLUG) is not None


def test_bad_confirm_token(client):
    assert client.get("/confirm/garbage").status_code == 404


# --- change alerts -----------------------------------------------------------


def move_round_3(site, current_team, hours=1):
    games = list(current_team.games)
    games[2] = replace(games[2], start=games[2].start + timedelta(hours=hours))
    site.teams[SLUG] = replace(current_team, games=games)


def test_change_emails_confirmed_subscribers_only(client, app, site, current_team):
    subscribe_and_confirm(client, app, "confirmed@example.com")
    client.post(f"/team/{SLUG}/alerts", data={"email": "pending@example.com"})
    move_round_3(site, current_team)

    with app.app_context():
        outbox().clear()
        assert check_fixtures(now=BEFORE_SEASON) == 1
        (msg,) = outbox()
        assert msg["To"] == "confirmed@example.com"
        assert "Round 3 vs Pat Bevs: time Sun 27 Sep, 2:10pm → Sun 27 Sep, 3:10pm" in msg.get_content()
        assert msg["List-Unsubscribe"].startswith("<https://fixtures.example/unsubscribe/")

        # Nothing new on the next run.
        assert check_fixtures(now=BEFORE_SEASON) == 0


def test_no_email_without_changes(client, app):
    subscribe_and_confirm(client, app)
    with app.app_context():
        outbox().clear()
        assert check_fixtures(now=BEFORE_SEASON) == 0
        assert outbox() == []


def test_empty_schedule_is_not_reported_as_cancellations(client, app, site, current_team):
    subscribe_and_confirm(client, app)
    site.teams[SLUG] = replace(current_team, games=[])
    with app.app_context():
        assert check_fixtures(now=BEFORE_SEASON) == 0
        assert db.baseline(SLUG).games  # baseline kept


def test_site_down_during_check(client, app, site):
    subscribe_and_confirm(client, app)
    site.down = True
    with app.app_context():
        assert check_fixtures(now=BEFORE_SEASON) == 0


def test_check_fixtures_cli(client, app, site, current_team):
    subscribe_and_confirm(client, app)
    move_round_3(site, current_team)
    result = app.test_cli_runner().invoke(args=["check-fixtures"])
    assert result.exit_code == 0, result.output
    assert "Sent" in result.output


def test_new_first_subscriber_gets_fresh_baseline(client, app, site, current_team):
    # Someone follows, leaves; the fixture changes; someone new follows.
    subscribe_and_confirm(client, app, "first@example.com")
    with app.app_context():
        sub = db.find_subscription("first@example.com", SLUG)
        db.delete_subscription(sub["id"])
    move_round_3(site, current_team)
    app.config["CACHE_MINUTES"] = 0
    subscribe_and_confirm(client, app, "second@example.com")

    with app.app_context():
        outbox().clear()
        assert check_fixtures(now=BEFORE_SEASON) == 0  # not told about the old change


# --- unsubscribing -----------------------------------------------------------


def unsubscribe_path(app, site, current_team, client):
    move_round_3(site, current_team)
    with app.app_context():
        outbox().clear()
        check_fixtures(now=BEFORE_SEASON)
        (path,) = links(outbox()[0], "/unsubscribe")
    return path


def test_unsubscribe(client, app, site, current_team):
    subscribe_and_confirm(client, app)
    path = unsubscribe_path(app, site, current_team, client)

    page = client.get(path).data
    assert b"Stop alerts for Short Kings" in page
    assert b"all 2 teams" not in page  # only one team to stop
    with app.app_context():
        assert db.find_subscription("me@example.com", SLUG) is not None  # GET changes nothing

    assert b"any more alerts" in client.post(path).data
    with app.app_context():
        assert db.find_subscription("me@example.com", SLUG) is None

    # Using the link again is harmless.
    assert client.post(path).status_code == 200


def test_bad_unsubscribe_token(client):
    assert client.post("/unsubscribe/garbage").status_code == 404


def test_confirm_token_cannot_unsubscribe(client, app):
    confirm_path = subscribe_and_confirm(client, app)
    token = confirm_path.rsplit("/", 1)[-1]
    assert client.post(f"/unsubscribe/{token}").status_code == 404


def test_secret_key_required_outside_debug(tmp_path, monkeypatch):
    monkeypatch.delenv("FLASK_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FLASK_SECRET_KEY"):
        create_app({"DATABASE": str(tmp_path / "x.sqlite3")})


@pytest.fixture
def other_team(site, current_team):
    """A second team whose season is also in progress."""
    team = replace(current_team, name="Other Team", slug="other-team-2")
    site.teams[team.slug] = team
    return team


def test_unsubscribe_from_all_teams(client, app, site, current_team, other_team):
    subscribe_and_confirm(client, app)
    client.post(f"/team/{other_team.slug}/alerts", data={"email": "me@example.com"})
    with app.app_context():
        (confirm_path,) = links(outbox()[-1], "/confirm")
    client.post(confirm_path)

    path = unsubscribe_path(app, site, current_team, client)
    assert b"Stop alerts for all 2 teams" in client.get(path).data
    client.post(path, data={"scope": "all"})
    with app.app_context():
        assert db.count_subscriptions_for_email("me@example.com") == 0


def test_one_click_unsubscribe_stops_only_that_team(client, app, site, current_team, other_team):
    subscribe_and_confirm(client, app)
    client.post(f"/team/{other_team.slug}/alerts", data={"email": "me@example.com"})
    path = unsubscribe_path(app, site, current_team, client)
    client.post(path, data={"List-Unsubscribe": "One-Click"})
    with app.app_context():
        assert db.find_subscription("me@example.com", SLUG) is None
        assert db.find_subscription("me@example.com", other_team.slug) is not None


# --- legal and retention -----------------------------------------------------


def test_emails_identify_sender_and_reason(client, app, site, current_team):
    subscribe_and_confirm(client, app)
    with app.app_context():
        confirmation = outbox()[0].get_content()
    assert "Sent by Test Operator (contact@fixtures.example)" in confirmation
    assert "https://fixtures.example/privacy" in confirmation

    move_round_3(site, current_team)
    with app.app_context():
        outbox().clear()
        check_fixtures(now=BEFORE_SEASON)
        alert = outbox()[0].get_content()
    assert "Sent by Test Operator" in alert
    assert "because you signed up" in alert
    assert "Stop these emails: https://fixtures.example/unsubscribe/" in alert


def test_privacy_page_and_footer(client):
    page = client.get("/privacy").data.decode()
    assert "Test Operator" in page
    assert "deleted after 7 days" in page
    assert 'href="/privacy"' in client.get("/").data.decode()


def test_unconfirmed_signups_are_purged_after_a_week(client, app):
    client.post(f"/team/{SLUG}/alerts", data={"email": "pending@example.com"})
    with app.app_context():
        check_fixtures(now=db.now() + timedelta(days=6))
        assert db.find_subscription("pending@example.com", SLUG) is not None
        check_fixtures(now=db.now() + timedelta(days=8))
        assert db.find_subscription("pending@example.com", SLUG) is None


def test_subscriptions_deleted_when_season_is_over(client, app, current_team):
    subscribe_and_confirm(client, app)
    last_game = max(g.start for g in current_team.games)
    with app.app_context():
        check_fixtures(now=last_game + timedelta(days=13))
        assert db.count_confirmed(SLUG) == 1
        check_fixtures(now=last_game + timedelta(days=15))
        assert db.count_confirmed(SLUG) == 0


def test_operator_name_required_to_send_real_email(tmp_path):
    with pytest.raises(RuntimeError, match="FLASK_OPERATOR_NAME"):
        create_app({
            "SECRET_KEY": "x",
            "DATABASE": str(tmp_path / "x.sqlite3"),
            "MAIL_SERVER": "smtp.example.com",
        })


# --- running as a service ----------------------------------------------------


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json == {"status": "ok"}


def test_proxy_headers_ignored_by_default(client, app):
    app.config["PUBLIC_URL"] = None
    r = client.get(f"/team/{SLUG}", headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "evil.example"})
    assert b"webcal://localhost/team/" in r.data


def test_proxy_headers_trusted_when_configured(tmp_path, site):
    app = create_app({
        "TESTING": True, "SECRET_KEY": "x", "DATABASE": str(tmp_path / "p.sqlite3"),
        "PROXY_COUNT": 1,
    })
    r = app.test_client().get(
        f"/team/{SLUG}",
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "fixtures.example"},
    )
    assert b'value="https://fixtures.example/team/short-kings-13.ics"' in r.data


def test_scheduler_keeps_going_after_a_failure(app, monkeypatch):
    from sydsocial_ics.web import commands

    calls, sleeps = [], []

    def flaky_check():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return 0

    monkeypatch.setattr(commands, "check_fixtures", flaky_check)
    with app.app_context():
        commands.run_scheduler(30, runs=3, sleep=sleeps.append)
    assert len(calls) == 3
    assert sleeps == [1800, 1800]


def test_backup_db(client, app, tmp_path):
    subscribe_and_confirm(client, app)
    target = tmp_path / "backups" / "copy.sqlite3"
    result = app.test_cli_runner().invoke(args=["backup-db", str(target)])
    assert result.exit_code == 0, result.output
    import sqlite3
    with sqlite3.connect(target) as conn:
        assert conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0] == 1


def test_find_and_delete_subscriber_commands(client, app):
    subscribe_and_confirm(client, app)
    runner = app.test_cli_runner()
    found = runner.invoke(args=["find-subscriber", "ME@example.com"])
    assert "email=me@example.com" in found.output and "team_slug=short-kings-13" in found.output
    deleted = runner.invoke(args=["delete-subscriber", "me@example.com", "--yes"])
    assert "Deleted 1 subscription(s)." in deleted.output
    assert "Nothing stored" in runner.invoke(args=["find-subscriber", "me@example.com"]).output
