from pathlib import Path

import pytest

from sydsocial_ics.scraper import parse_team_page

FIXTURES = Path(__file__).parent / "fixtures"
CURRENT_URL = "https://sydneysocialbasketball.com.au/team/short-kings-13/"
ARCHIVED_URL = "https://sydneysocialbasketball.com.au/team/fast-brakes-8/"


@pytest.fixture
def current_team():
    """A season in progress: no season suffix on names, last game not yet played."""
    return parse_team_page((FIXTURES / "current_season.html").read_text(), CURRENT_URL)


@pytest.fixture
def archived_team():
    """A finished season: names carry a "2025 s4" suffix, includes finals."""
    return parse_team_page((FIXTURES / "archived_season.html").read_text(), ARCHIVED_URL)
