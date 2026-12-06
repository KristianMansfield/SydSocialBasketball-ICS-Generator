"""Get teams for the web app, from the cache when it is fresh enough."""

from __future__ import annotations

import logging
from datetime import timedelta

import requests
from flask import current_app

from sydsocial_ics.models import Team
from sydsocial_ics.scraper import ScheduleNotFound, fetch_team, team_url
from sydsocial_ics.web import db

log = logging.getLogger(__name__)


class TeamNotFound(LookupError):
    """There is no team page (or no schedule on it) for this slug."""


class SiteUnavailable(RuntimeError):
    """The league's site could not be reached and nothing is cached."""


def get_team(slug: str, *, refresh: bool = False) -> Team:
    """The team for ``slug``.

    Uses the cached copy if it is younger than ``CACHE_MINUTES``. If the site
    can't be reached, falls back to an older cached copy rather than failing.
    With ``refresh=True`` it always fetches, and errors are raised, never
    papered over with the cache: the change checker needs to know.
    """
    if not refresh:
        max_age = timedelta(minutes=current_app.config["CACHE_MINUTES"])
        if (team := db.cached_team(slug, max_age)) is not None:
            return team

    try:
        team = fetch_team(team_url(slug))
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise TeamNotFound(slug) from exc
        return _stale_or_raise(slug, exc, refresh)
    except requests.RequestException as exc:
        return _stale_or_raise(slug, exc, refresh)
    except ScheduleNotFound as exc:
        raise TeamNotFound(slug) from exc

    db.save_team(team)
    return team


def _stale_or_raise(slug: str, exc: Exception, refresh: bool) -> Team:
    if not refresh and (team := db.cached_team(slug)) is not None:
        log.warning("Serving stale copy of %s: %s", slug, exc)
        return team
    raise SiteUnavailable(str(exc)) from exc
