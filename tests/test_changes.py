from dataclasses import replace
from datetime import datetime, timedelta, timezone

from sydsocial_ics.changes import diff_fixtures, format_start
from sydsocial_ics.models import SYDNEY

BEFORE_SEASON = datetime(2026, 9, 1, tzinfo=timezone.utc)


def with_games(team, games):
    return replace(team, games=games)


def test_no_changes(current_team):
    assert diff_fixtures(current_team, current_team, BEFORE_SEASON) == []


def test_time_change_is_one_change_not_remove_and_add(current_team):
    games = list(current_team.games)
    games[2] = replace(games[2], start=games[2].start + timedelta(hours=1))
    changes = diff_fixtures(current_team, with_games(current_team, games), BEFORE_SEASON)

    assert len(changes) == 1
    assert changes[0].kind == "changed"
    assert changes[0].fields == ("start",)
    assert changes[0].describe() == (
        "Round 3 vs Pat Bevs: time Sun 27 Sep, 2:10pm → Sun 27 Sep, 3:10pm"
    )


def test_court_and_opponent_changes(current_team):
    games = list(current_team.games)
    games[0] = replace(games[0], court="Elsewhere", opponent="Someone")
    (change,) = diff_fixtures(current_team, with_games(current_team, games), BEFORE_SEASON)
    assert change.fields == ("court", "opponent")
    assert "court JJ Cahill Memorial HS → Elsewhere" in change.describe()


def test_added_and_removed(current_team):
    extra = replace(current_team.games[-1], round="Semi Finals",
                    start=current_team.games[-1].start + timedelta(days=7))
    new = with_games(current_team, current_team.games[1:] + [extra])
    changes = diff_fixtures(current_team, new, BEFORE_SEASON)
    assert [c.kind for c in changes] == ["removed", "added"]
    assert changes[0].describe().startswith("Cancelled: Round 1, Sun 13 Sep, 1:20pm")
    assert changes[1].describe().startswith("New game: Semi Finals")


def test_result_changes_are_ignored(current_team):
    games = [replace(g, result="1 - 2 (lose)") for g in current_team.games]
    assert diff_fixtures(current_team, with_games(current_team, games), BEFORE_SEASON) == []


def test_changes_to_played_games_are_ignored(current_team):
    games = list(current_team.games)
    games[0] = replace(games[0], court="Elsewhere")  # Round 1 was 13 Sep
    mid_season = datetime(2026, 10, 1, tzinfo=timezone.utc)
    assert diff_fixtures(current_team, with_games(current_team, games), mid_season) == []


def test_format_start_uses_sydney_time():
    assert format_start(datetime(2026, 12, 6, 8, 10, tzinfo=timezone.utc)) == "Sun 6 Dec, 7:10pm"
    assert format_start(datetime(2026, 6, 1, 0, 5, tzinfo=SYDNEY)) == "Mon 1 Jun, 12:05am"
