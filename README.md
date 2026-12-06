# SydSocialBasketball-ICS-Generator

Turn a [Sydney Social Basketball](https://sydneysocialbasketball.com.au) team page into an `.ics`
calendar file you can import into any calendar app (Proton Calendar, Google, Apple, Outlook…).

## Features
* One calendar event per game, with the court as the location and the round, competition and
  result (once played) in the description.
* Times are in Australia/Sydney time, with daylight saving handled.
* Several teams at once, either as one file per team or merged into a single calendar.
* Each game's UID is based on the team and round, so re-importing an updated file
  (e.g. after a game time changes) updates the existing event instead of creating a duplicate.
* A web app ([docs/web-app.md](docs/web-app.md)) where anyone can paste their team's link,
  download or subscribe to the calendar, and sign up for an email when the fixture changes.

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
  changes.py   compare two versions of a fixture
  cli.py       the sydsocial-ics command
  web/         the Flask web app
deploy/        nginx site config
docs/          web app, deployment and compliance guides, design decisions
tests/         pytest suite, run against saved copies of real team pages
```

## Development
```sh
uv run pytest
```
