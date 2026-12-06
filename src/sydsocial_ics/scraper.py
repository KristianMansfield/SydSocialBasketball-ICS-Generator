"""Fetch and parse Sydney Social Basketball team pages."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup, Tag

from sydsocial_ics.models import SYDNEY, Game, Team

log = logging.getLogger(__name__)

SITE = "https://sydneysocialbasketball.com.au"
REQUEST_TIMEOUT = 20  # seconds
USER_AGENT = "sydsocial-ics"

# Once a season is archived the site appends its label to every team name,
# e.g. "Fast Brakes 2025 s4", "Short Kings 2026 s2 preseason", "Pilgrims 2019 s2 grading".
_SEASON_SUFFIX = re.compile(r"\s+\d{4}\s+s\d+(?:\s+[a-z-]+)?\s*$", re.IGNORECASE)
_RESULT = re.compile(r"\d+\s*-\s*\d+\s*\(\w+\)")
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class ScheduleNotFound(ValueError):
    """The page did not contain a team header and games schedule."""


def is_valid_slug(slug: str) -> bool:
    return bool(_SLUG.fullmatch(slug))


def team_url(slug: str) -> str:
    """The team page URL for ``slug`` on the official site."""
    if not is_valid_slug(slug):
        raise ValueError(f"Not a valid team slug: {slug!r}")
    return f"{SITE}/team/{slug}/"


def parse_team_slug(text: str) -> str | None:
    """Get the team slug from a pasted team URL (or a bare slug).

    Returns None unless ``text`` is a team page on the official site, e.g.
    ``https://sydneysocialbasketball.com.au/team/short-kings-13/``.
    """
    text = text.strip()
    if is_valid_slug(text.lower()):
        return text.lower()
    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = (parsed.hostname or "").removeprefix("www.")
    parts = [p for p in parsed.path.split("/") if p]
    if host != urlparse(SITE).hostname or len(parts) != 2 or parts[0] != "team":
        return None
    slug = parts[1].lower()
    return slug if is_valid_slug(slug) else None


def fetch_team(url: str, session: requests.Session | None = None) -> Team:
    """Download a team page and parse it into a :class:`Team`."""
    http = session or requests.Session()
    response = http.get(url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    return parse_team_page(response.text, url)


def parse_team_page(html: str, url: str) -> Team:
    """Parse a team page's HTML into a :class:`Team`."""
    soup = BeautifulSoup(html, "html.parser")
    name, competition = _parse_header(soup)
    return Team(
        name=name,
        competition=competition,
        url=url,
        slug=_slug_from_url(url),
        games=_parse_games(soup),
    )


def _parse_header(soup: BeautifulSoup) -> tuple[str, str]:
    heading = soup.select_one("div.team-overview h1")
    if heading is None:
        raise ScheduleNotFound("No team heading found; is this a team page URL?")

    competition = ""
    if small := heading.find("small"):
        competition = _text(small).removeprefix("@").strip()
        small.extract()

    return _strip_season(_text(heading)), competition


def _parse_games(soup: BeautifulSoup) -> list[Game]:
    # The page renders the schedule twice: a grid for mobile and a table for
    # desktop. The table is the easier of the two to read.
    table = soup.select_one("div.games-schedule table")
    if table is None:
        raise ScheduleNotFound("No games schedule found on the page.")

    headers = [_text(th).lower() for th in table.select("thead th")]
    games = []
    for row in table.select("tbody tr"):
        cells = dict(zip(headers, row.find_all("td")))
        try:
            games.append(_parse_game(cells))
        except (KeyError, ValueError) as exc:
            log.warning("Skipping unreadable schedule row %r: %s", _text(row), exc)
    return games


def _parse_game(cells: dict[str, Tag]) -> Game:
    start = datetime.strptime(
        f"{_text(cells['date'])} {_text(cells['time'])}", "%d/%m/%Y %I:%M%p"
    ).replace(tzinfo=SYDNEY)

    result = None
    if score := cells.get("score"):
        if match := _RESULT.search(_text(score)):
            result = " ".join(match.group().split())

    return Game(
        round=_text(cells["round"]),
        start=start,
        court=_text(cells["court"]),
        opponent=_strip_season(_text(cells["opponent"])) or "TBC",
        result=result,
    )


def _text(tag: Tag) -> str:
    """The tag's text with runs of whitespace collapsed to single spaces."""
    return " ".join(tag.get_text(" ").split())


def _strip_season(name: str) -> str:
    return _SEASON_SUFFIX.sub("", name)


def _slug_from_url(url: str) -> str:
    return urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
