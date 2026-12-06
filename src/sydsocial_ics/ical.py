"""Build iCalendar data from parsed teams."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone

from icalendar import Calendar, Event

from sydsocial_ics.models import Team

DEFAULT_GAME_LENGTH = timedelta(minutes=45)
PRODID = "-//sydsocial-ics//Sydney Social Basketball schedule//EN"


def build_calendar(
    teams: Iterable[Team],
    *,
    name: str | None = None,
    game_length: timedelta = DEFAULT_GAME_LENGTH,
) -> Calendar:
    """Build one calendar holding every game of every team in ``teams``.

    ``name`` is the calendar's display name; it defaults to the team names.
    """
    teams = list(teams)
    stamp = datetime.now(timezone.utc)

    cal = Calendar()
    cal.add("prodid", PRODID)
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("x-wr-calname", name or ", ".join(team.name for team in teams))

    seen_uids: set[str] = set()
    for team in teams:
        for game in team.games:
            uid = team.game_uid(game)
            # A round label should be unique within a season, but don't let a
            # site quirk make two events share a UID and overwrite each other.
            base, n = uid, 1
            while uid in seen_uids:
                n += 1
                uid = base.replace("@", f"-{n}@", 1)
            seen_uids.add(uid)

            description = [f"{game.round} · {team.competition}".strip(" ·")]
            if game.result:
                description.append(f"Result: {game.result}")
            description.append(team.url)

            event = Event()
            event.add("uid", uid)
            event.add("dtstamp", stamp)
            event.add("dtstart", game.start)
            event.add("dtend", game.start + game_length)
            event.add("summary", f"{team.name} vs {game.opponent}")
            event.add("location", game.court)
            event.add("description", "\n".join(description))
            event.add("url", team.url)
            cal.add_component(event)

    # Emit a VTIMEZONE for Australia/Sydney so clients don't have to guess,
    # covering only the years the games span rather than 1970-2038.
    starts = [game.start.date() for team in teams for game in team.games]
    if starts:
        cal.add_missing_timezones(
            first_date=date(min(starts).year, 1, 1),
            last_date=date(max(starts).year + 1, 12, 31),
        )
    return cal
