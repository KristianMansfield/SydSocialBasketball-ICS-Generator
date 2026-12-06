from dataclasses import replace
from datetime import timedelta

from icalendar import Calendar

from sydsocial_ics.ical import build_calendar


def events(cal):
    return [c for c in Calendar.from_ical(cal.to_ical()).walk("VEVENT")]


def test_one_event_per_game(current_team):
    evs = events(build_calendar([current_team]))
    assert len(evs) == len(current_team.games)

    first = evs[0]
    assert str(first["summary"]) == "Short Kings vs Marks lions"
    assert str(first["location"]) == "JJ Cahill Memorial HS"
    assert first["dtstart"].dt == current_team.games[0].start
    assert first["dtend"].dt - first["dtstart"].dt == timedelta(minutes=45)
    assert "Result: 0 - 0 (win)" in str(first["description"])
    assert "dtstamp" in first


def test_times_are_in_sydney_with_vtimezone(current_team):
    ical = build_calendar([current_team]).to_ical().decode()
    assert "DTSTART;TZID=Australia/Sydney:20260913T132000" in ical
    assert "BEGIN:VTIMEZONE" in ical


def test_empty_team_still_builds(current_team):
    cal = build_calendar([replace(current_team, games=[])])
    assert events(cal) == []


def test_uids_are_stable_and_survive_reschedules(current_team):
    uids = [str(e["uid"]) for e in events(build_calendar([current_team]))]
    assert uids[0] == "short-kings-13-round-1@sydsocial-ics"

    moved = replace(
        current_team,
        games=[replace(g, start=g.start + timedelta(hours=2)) for g in current_team.games],
    )
    assert [str(e["uid"]) for e in events(build_calendar([moved]))] == uids


def test_duplicate_rounds_get_distinct_uids(current_team):
    game = current_team.games[0]
    team = replace(current_team, games=[game, replace(game, opponent="Someone else")])
    uids = [str(e["uid"]) for e in events(build_calendar([team]))]
    assert len(set(uids)) == 2


def test_combines_teams(current_team, archived_team):
    cal = build_calendar([current_team, archived_team])
    assert len(events(cal)) == len(current_team.games) + len(archived_team.games)
    assert str(cal["x-wr-calname"]) == "Short Kings, Fast Brakes"


def test_custom_game_length(current_team):
    first = events(build_calendar([current_team], game_length=timedelta(hours=1)))[0]
    assert first["dtend"].dt - first["dtstart"].dt == timedelta(hours=1)
