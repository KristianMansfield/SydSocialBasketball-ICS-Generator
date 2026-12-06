"""Plain data types shared by the scraper and the calendar builder."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime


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


@dataclass(frozen=True)
class Team:
    """A team's season: one page on the site, e.g. ``/team/short-kings-13/``."""

    name: str
    competition: str
    url: str
    slug: str  # last path segment of ``url``; unique per team per season
    games: list[Game] = field(default_factory=list)

    def game_uid(self, game: Game) -> str:
        """A UID for ``game`` that stays the same between runs.

        It is keyed on the round rather than the date or time, so that when a
        game is rescheduled, calendar apps update the existing event instead
        of adding a second one.
        """
        key = slugify(game.round) or game.start.strftime("%Y%m%d")
        return f"{self.slug}-{key}@sydsocial-ics"
