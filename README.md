# SydSocialBasketball-ICS-Generator

Turn a [Sydney Social Basketball](https://sydneysocialbasketball.com.au) team page into a
calendar you can import or subscribe to in any calendar app (Proton Calendar, Google, Apple,
Outlook…), and optionally get an email when a game moves.

An unofficial tool, not affiliated with Sydney Social Basketball.

## Features
* One calendar event per game, with the court as the location and the round, competition and
  result (once played) in the description.
* Times are in Australia/Sydney time, with daylight saving handled.
* Several teams at once, either as one file per team or merged into a single calendar.
* Each game's UID is based on the team and round, so re-importing an updated file
  (e.g. after a game time changes) updates the existing event instead of creating a duplicate.
* A web app ([docs/web-app.md](docs/web-app.md)) where anyone can paste their team's link,
  subscribe to or download the calendar, and sign up for an email when the fixture changes.
* Fixture alerts that are careful with email: double opt-in, sent about two days before an
  affected game, combined into one email per person, and paused by a circuit breaker if
  something looks wrong. Consent, privacy and retention are covered in
  [docs/compliance.md](docs/compliance.md).
* Packaged as a Docker service to run behind nginx ([docs/deployment.md](docs/deployment.md)).

### Not yet implemented
* Following a team from one season to the next
* Finding your teams from your account

## Installation
Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```sh
git clone git@github.com:KristianMansfield/SydSocialBasketball-ICS-Generator.git
cd SydSocialBasketball-ICS-Generator
uv sync
```

(Without uv: create a virtualenv and `pip install -e .`, then drop the `uv run` prefix below.)

## Usage
Pass the full URL of each team's page. The site gives every team a new page each season
(e.g. `short-kings-12` → `short-kings-13`), so use the URL for the current season.

```sh
# One file per team, written to the current directory (short-kings.ics, fast-brakes.ics)
uv run sydsocial-ics https://sydneysocialbasketball.com.au/team/short-kings-13/ \
                     https://sydneysocialbasketball.com.au/team/fast-brakes-8/

# All teams merged into one calendar
uv run sydsocial-ics URL1 URL2 -o my-games.ics

# With no URLs, you are prompted for one
uv run sydsocial-ics
```

Options:

| Option | Meaning |
| --- | --- |
| `-o FILE`, `--output FILE` | Write every team's games into one file |
| `-d DIR`, `--output-dir DIR` | Directory for the per-team files (default: current directory) |
| `--game-length MINUTES` | Length of each event (default: 45) |

Then import the `.ics` file into your calendar app.

## Web app
```sh
FLASK_SECRET_KEY=dev uv run flask --app sydsocial_ics.web run --debug
```
Then open <http://127.0.0.1:5000>. Emails are printed to the terminal until a mail server is
configured. To run it in production with Docker behind nginx, see
[docs/deployment.md](docs/deployment.md). Configuration, deployment and how alerts work are in
[docs/web-app.md](docs/web-app.md); the reasoning behind the design is in
[docs/decisions.md](docs/decisions.md).

## Project layout
```
src/sydsocial_ics/
  scraper.py   fetch a team page and parse it into Team / Game objects
  models.py    the Team and Game dataclasses, their JSON form and stable per-game keys
  ical.py      build an icalendar.Calendar from one or more teams
  changes.py   compare two versions of a fixture; decide which changes to email, and when
  cli.py       the sydsocial-ics command
  web/         the Flask web app (views, alerts, SQLite, mail, commands)
deploy/        nginx site config
docs/          web app, deployment and compliance guides, design decisions
tests/         pytest suite, run against saved copies of real team pages
Dockerfile, compose.yaml, .env.example   the Docker service
```

## Development
```sh
uv run pytest
```

[CLAUDE.md](CLAUDE.md) summarises the conventions for working on the code.

## Licence
Copyright (c) 2026 Kristian Mansfield. All rights reserved; see [LICENSE](LICENSE). You're
welcome to read the code, but using, copying, modifying, hosting or redistributing it needs
written permission. Versions published earlier under the MIT License stay under that licence.
