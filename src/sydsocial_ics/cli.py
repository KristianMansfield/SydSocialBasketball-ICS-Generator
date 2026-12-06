"""Command-line entry point: ``sydsocial-ics URL [URL ...]``."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import timedelta
from pathlib import Path

import requests

from sydsocial_ics.ical import DEFAULT_GAME_LENGTH, build_calendar
from sydsocial_ics.models import slugify
from sydsocial_ics.scraper import ScheduleNotFound, fetch_team


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="sydsocial-ics",
        description="Download Sydney Social Basketball team schedules as .ics files.",
        epilog="Example: sydsocial-ics https://sydneysocialbasketball.com.au/team/short-kings-13/",
    )
    parser.add_argument(
        "urls",
        nargs="*",
        metavar="URL",
        help="team page URL(s); you will be prompted if none are given",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="write every team's games into this one file, instead of one file per team",
    )
    parser.add_argument(
        "-d",
        "--output-dir",
        type=Path,
        default=Path("."),
        help="directory for the per-team files (default: current directory)",
    )
    parser.add_argument(
        "--game-length",
        type=int,
        default=int(DEFAULT_GAME_LENGTH.total_seconds() // 60),
        metavar="MINUTES",
        help="length of each calendar event in minutes (default: %(default)s)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.INFO)
    args = parse_args(argv)
    urls = args.urls or [input("Enter the team URL: ").strip()]
    game_length = timedelta(minutes=args.game_length)

    session = requests.Session()
    teams = []
    for url in urls:
        try:
            team = fetch_team(url, session)
        except (requests.RequestException, ScheduleNotFound) as exc:
            print(f"error: {url}: {exc}", file=sys.stderr)
            return 1
        print(f"{team.name}: {len(team.games)} games")
        teams.append(team)

    if args.output:
        outputs = [(args.output, teams)]
    else:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        outputs = [(args.output_dir / f"{slugify(t.name)}.ics", [t]) for t in teams]

    for path, group in outputs:
        path.write_bytes(build_calendar(group, game_length=game_length).to_ical())
        print(f"Wrote {path}")
    return 0
