"""Work out what changed between two versions of a team's fixture."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sydsocial_ics.models import SYDNEY, Game, Team

# The parts of a game worth telling someone about. The result is deliberately
# absent: scores being filled in after a game is not a fixture change.
WATCHED_FIELDS = ("start", "court", "opponent")


@dataclass(frozen=True)
class FixtureChange:
    """One game that was added, removed or changed."""

    kind: str  # "added", "removed" or "changed"
    old: Game | None
    new: Game | None
    fields: tuple[str, ...] = ()  # for "changed": which of WATCHED_FIELDS differ

    def describe(self) -> str:
        """A one-line, human-readable summary for an email."""
        if self.kind == "added":
            return f"New game: {_summary(self.new)}"
        if self.kind == "removed":
            return f"Cancelled: {_summary(self.old)}"
        parts = []
        if "start" in self.fields:
            parts.append(f"time {format_start(self.old.start)} → {format_start(self.new.start)}")
        if "court" in self.fields:
            parts.append(f"court {self.old.court} → {self.new.court}")
        if "opponent" in self.fields:
            parts.append(f"opponent {self.old.opponent} → {self.new.opponent}")
        return f"{self.new.round} vs {self.new.opponent}: " + "; ".join(parts)


def diff_fixtures(old: Team, new: Team, now: datetime | None = None) -> list[FixtureChange]:
    """The changes from ``old`` to ``new`` that affect games not yet played.

    Games are matched by :meth:`Team.keyed_games` (their round), so a game
    moved to another day shows up as one change, not a removal plus an addition.
    """
    now = now or datetime.now(timezone.utc)
    before, after = old.keyed_games(), new.keyed_games()
    changes = []

    for key, game in after.items():
        previous = before.get(key)
        if previous is None:
            if game.start > now:
                changes.append(FixtureChange("added", None, game))
            continue
        fields = tuple(f for f in WATCHED_FIELDS if getattr(previous, f) != getattr(game, f))
        if fields and (previous.start > now or game.start > now):
            changes.append(FixtureChange("changed", previous, game, fields))

    for key, game in before.items():
        if key not in after and game.start > now:
            changes.append(FixtureChange("removed", game, None))

    return sorted(changes, key=lambda c: (c.new or c.old).start)


def format_start(start: datetime) -> str:
    """E.g. "Sun 6 Dec, 7:10pm" in Sydney time."""
    local = start.astimezone(SYDNEY)
    hour = local.hour % 12 or 12
    suffix = "am" if local.hour < 12 else "pm"
    return f"{local:%a} {local.day} {local:%b}, {hour}:{local:%M}{suffix}"


def _summary(game: Game) -> str:
    return f"{game.round}, {format_start(game.start)} vs {game.opponent} at {game.court}"
