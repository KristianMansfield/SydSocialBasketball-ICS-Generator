"""Work out what changed between two versions of a team's fixture."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from sydsocial_ics.models import SYDNEY, Game, Team

# The parts of a game worth telling someone about. The result is deliberately
# absent: scores being filled in after a game is not a fixture change.
WATCHED_FIELDS = ("start", "court", "opponent")


@dataclass(frozen=True)
class FixtureChange:
    """One game that was added, removed or changed."""

    kind: str  # "added", "removed" or "changed"
    key: str  # the game's key in Team.keyed_games()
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

    def games(self) -> list[Game]:
        """The game before and/or after the change."""
        return [g for g in (self.old, self.new) if g is not None]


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
                changes.append(FixtureChange("added", key, None, game))
            continue
        fields = tuple(f for f in WATCHED_FIELDS if getattr(previous, f) != getattr(game, f))
        if fields and (previous.start > now or game.start > now):
            changes.append(FixtureChange("changed", key, previous, game, fields))

    for key, game in before.items():
        if key not in after and game.start > now:
            changes.append(FixtureChange("removed", key, game, None))

    return sorted(changes, key=lambda c: (c.new or c.old).start)


def due_changes(
    changes: list[FixtureChange], now: datetime, window: timedelta | None
) -> list[FixtureChange]:
    """The changes worth emailing about now.

    With a ``window`` (e.g. 48 hours), only changes touching a game that
    starts within it, before or after the change, are due. A change to a game
    further off waits until the game comes within the window, so it is
    emailed once, shortly before it matters, however many times it was
    edited in between. Calendar subscribers see it straight away regardless.
    With no window, every change is due immediately.
    """
    if not window:
        return list(changes)
    horizon = now + window
    return [c for c in changes if any(now < g.start <= horizon for g in c.games())]


def signature(changes: list[FixtureChange]) -> str:
    """A fingerprint of ``changes``, to tell whether they are still the same
    on the next check (see ``alerts.check_fixtures``)."""

    def watched(game: Game | None):
        return None if game is None else [str(getattr(game, f)) for f in WATCHED_FIELDS]

    return json.dumps(sorted([c.kind, c.key, watched(c.old), watched(c.new)] for c in changes))


def accept_changes(baseline: Team, fresh: Team, changes: list[FixtureChange]) -> Team:
    """``baseline`` updated with just ``changes`` taken from ``fresh``.

    Changes not yet emailed about stay out of the baseline, so they are still
    found, and emailed, on a later check.
    """
    merged = baseline.keyed_games()
    after = fresh.keyed_games()
    for change in changes:
        if change.key in after:
            merged[change.key] = after[change.key]
        else:
            merged.pop(change.key, None)
    return replace(fresh, games=sorted(merged.values(), key=lambda g: g.start))


def format_start(start: datetime) -> str:
    """E.g. "Sun 6 Dec, 7:10pm" in Sydney time."""
    local = start.astimezone(SYDNEY)
    hour = local.hour % 12 or 12
    suffix = "am" if local.hour < 12 else "pm"
    return f"{local:%a} {local.day} {local:%b}, {hour}:{local:%M}{suffix}"


def _summary(game: Game) -> str:
    return f"{game.round}, {format_start(game.start)} vs {game.opponent} at {game.court}"
