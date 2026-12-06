"""Plain data types shared by the scraper, the calendar builder and the web app."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

SYDNEY = ZoneInfo("Australia/Sydney")


def slugify(text: str) -> str:
    """Lower-case ``text`` and reduce it to ``a-z0-9`` words joined by hyphens."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@dataclass(frozen=True)
class Game:
    """A single fixture as listed on a team page."""

    round: str
    start: datetime  # timezone-aware, Australia/Sydney
    court: str
    opponent: str
    result: str | None = None  # e.g. "24 - 37 (lose)"; None until played

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "start": self.start.isoformat()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Game:
        # Stored as an ISO string with a fixed offset; restore the named zone so
        # calendars get a TZID and daylight saving right.
        start = datetime.fromisoformat(data["start"]).astimezone(SYDNEY)
        return cls(**{**data, "start": start})


@dataclass(frozen=True)
class Team:
    """A team's season: one page on the site, e.g. ``/team/short-kings-13/``."""

    name: str
    competition: str
    url: str
    slug: str  # last path segment of ``url``; unique per team per season
    games: list[Game] = field(default_factory=list)

    def keyed_games(self) -> dict[str, Game]:
        """The games keyed by a stable identifier, in page order.

        The key is the round ("round-3", "grand-final") rather than the date
        or time, so a rescheduled game keeps its key. It is used for calendar
        UIDs, so calendar apps update the existing event, and for spotting
        fixture changes. Should a round ever appear twice, later ones get
        "-2", "-3", ... appended.
        """
        keyed: dict[str, Game] = {}
        for game in self.games:
            base = slugify(game.round) or game.start.strftime("%Y%m%d")
            key, n = base, 1
            while key in keyed:
                n += 1
                key = f"{base}-{n}"
            keyed[key] = game
        return keyed

    def uid(self, key: str) -> str:
        """The calendar UID for the game with ``key`` (see :meth:`keyed_games`)."""
        return f"{self.slug}-{key}@sydsocial-ics"

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "games": [g.to_dict() for g in self.games]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Team:
        return cls(**{**data, "games": [Game.from_dict(g) for g in data["games"]]})
