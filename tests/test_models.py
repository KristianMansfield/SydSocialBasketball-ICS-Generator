import json
from dataclasses import replace

import pytest

from sydsocial_ics.models import SYDNEY, Team
from sydsocial_ics.scraper import parse_team_slug, team_url


def test_json_round_trip_keeps_sydney_zone(current_team):
    restored = Team.from_dict(json.loads(json.dumps(current_team.to_dict())))
    assert restored == current_team
    # A fixed +11:00 offset would equal the original but lose daylight saving.
    assert restored.games[0].start.tzinfo == SYDNEY


def test_keyed_games_by_round(current_team):
    keys = list(current_team.keyed_games())
    assert keys[:2] == ["round-1", "round-2"]


def test_keyed_games_disambiguates_repeated_rounds(current_team):
    game = current_team.games[0]
    team = replace(current_team, games=[game, game, game])
    assert list(team.keyed_games()) == ["round-1", "round-1-2", "round-1-3"]


@pytest.mark.parametrize(
    "text, slug",
    [
        ("https://sydneysocialbasketball.com.au/team/short-kings-13/", "short-kings-13"),
        ("https://www.sydneysocialbasketball.com.au/team/short-kings-13", "short-kings-13"),
        ("sydneysocialbasketball.com.au/team/Short-Kings-13/", "short-kings-13"),
        ("  short-kings-13 ", "short-kings-13"),
        ("https://sydneysocialbasketball.com.au/team/short-kings-13/?x=1#top", "short-kings-13"),
        ("https://evil.example.com/team/short-kings-13/", None),
        ("https://sydneysocialbasketball.com.au.evil.com/team/x/", None),
        ("https://sydneysocialbasketball.com.au/match/some-game/", None),
        ("https://sydneysocialbasketball.com.au/team/../admin/", None),
        ("http://localhost:8080/team/x/", None),
        ("", None),
    ],
)
def test_parse_team_slug(text, slug):
    assert parse_team_slug(text) == slug


def test_team_url_rejects_bad_slugs():
    assert team_url("short-kings-13") == "https://sydneysocialbasketball.com.au/team/short-kings-13/"
    with pytest.raises(ValueError):
        team_url("../etc")
