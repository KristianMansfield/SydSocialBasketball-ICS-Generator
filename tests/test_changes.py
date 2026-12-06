from dataclasses import replace
from datetime import datetime, timedelta, timezone

from sydsocial_ics.changes import (
    accept_changes,
    diff_fixtures,
    due_changes,
    format_start,
    signature,
)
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


# --- what to email, and when ---------------------------------------------------

ROUND_3 = datetime(2026, 9, 27, 4, 10, tzinfo=timezone.utc)  # 2:10pm Sydney


def moved_round_3(team, hours):
    games = list(team.games)
    games[2] = replace(games[2], start=games[2].start + timedelta(hours=hours))
    return with_games(team, games)


def test_due_changes_only_within_window(current_team):
    changes = diff_fixtures(current_team, moved_round_3(current_team, 1), BEFORE_SEASON)
    window = timedelta(hours=48)
    assert due_changes(changes, ROUND_3 - timedelta(days=3), window) == []
    assert due_changes(changes, ROUND_3 - timedelta(days=1), window) == changes
    assert due_changes(changes, ROUND_3 - timedelta(days=3), timedelta(0)) == changes


def test_game_moved_away_from_window_is_due(current_team):
    # Tomorrow's game pushed back a month: tell people now, not in a month.
    changes = diff_fixtures(current_team, moved_round_3(current_team, 24 * 30), BEFORE_SEASON)
    assert due_changes(changes, ROUND_3 - timedelta(days=1), timedelta(hours=48)) == changes


def test_signature_tracks_the_changes_not_scores(current_team):
    one = diff_fixtures(current_team, moved_round_3(current_team, 1), BEFORE_SEASON)
    two = diff_fixtures(current_team, moved_round_3(current_team, 2), BEFORE_SEASON)
    assert signature(one) == signature(list(one))
    assert signature(one) != signature(two)


def test_accept_changes_keeps_unsent_changes_out_of_baseline(current_team):
    fresh = moved_round_3(current_team, 1)
    games = list(fresh.games)
    games[5] = replace(games[5], court="Elsewhere")  # a later change, not sent yet
    fresh = with_games(fresh, games)

    sent = [c for c in diff_fixtures(current_team, fresh, BEFORE_SEASON) if c.key == "round-3"]
    new_baseline = accept_changes(current_team, fresh, sent)
    remaining = diff_fixtures(new_baseline, fresh, BEFORE_SEASON)
    assert [c.key for c in remaining] == ["round-6"]
