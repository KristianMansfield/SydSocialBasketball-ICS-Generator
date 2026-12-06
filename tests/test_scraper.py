from datetime import datetime

import pytest

from sydsocial_ics.scraper import SYDNEY, ScheduleNotFound, parse_team_page


def test_parses_team_header(current_team):
    assert current_team.name == "Short Kings"
    assert current_team.competition == "Mascot Sunday B (Mens)"
    assert current_team.slug == "short-kings-13"


def test_parses_every_game(current_team):
    assert len(current_team.games) == 12
    first = current_team.games[0]
    assert first.round == "Round 1"
    assert first.start == datetime(2026, 9, 13, 13, 20, tzinfo=SYDNEY)
    assert first.court == "JJ Cahill Memorial HS"
    assert first.opponent == "Marks lions"


def test_result_only_for_played_games(current_team):
    assert current_team.games[1].result == "24 - 42 (lose)"
    assert current_team.games[-1].result is None  # "Starts in: ..." on the page


def test_strips_archived_season_suffix(archived_team):
    assert archived_team.name == "Fast Brakes"
    assert archived_team.competition == "Arncliffe Tuesday B (Mixed) 2025 s4"
    assert archived_team.games[0].opponent == "Dingoes"
    assert archived_team.games[1].opponent == "Airballers 2.0"


def test_finals_rounds(archived_team):
    assert [g.round for g in archived_team.games[-2:]] == ["Semi Finals", "Grand Final"]


def test_pm_times_across_months(archived_team):
    assert archived_team.games[1].start == datetime(2026, 1, 13, 19, 0, tzinfo=SYDNEY)


def test_rejects_pages_without_a_schedule():
    with pytest.raises(ScheduleNotFound):
        parse_team_page("<html><body>Not found</body></html>", "https://example.com/team/x/")


def test_skips_unreadable_rows(caplog):
    html = """
    <div class="team-overview"><h1>Team <small>@ Comp</small></h1></div>
    <div class="games-schedule"><table>
      <thead><tr><th>Round</th><th>Date</th><th>Time</th><th>Court</th><th>Opponent</th></tr></thead>
      <tbody>
        <tr><td>Round 1</td><td>TBA</td><td>TBA</td><td>Court</td><td>Other</td></tr>
        <tr><td>Round 2</td><td>01/02/2026</td><td>6:30pm</td><td>Court</td><td>Other</td></tr>
      </tbody>
    </table></div>
    """
    team = parse_team_page(html, "https://example.com/team/team/")
    assert [g.round for g in team.games] == ["Round 2"]
    assert "Skipping unreadable schedule row" in caplog.text
