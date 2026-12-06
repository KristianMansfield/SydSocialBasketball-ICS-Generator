# CLAUDE.md

Guidance for working on this repository. Background and reasoning live in `docs/`; read
`docs/decisions.md` before changing how alerts, storage or deployment work.

## What this is

Scrapes Sydney Social Basketball team pages (`https://sydneysocialbasketball.com.au/team/<slug>/`)
and turns the fixture into iCalendar data, via a CLI (`sydsocial-ics`) and a Flask web app.
The web app serves subscribable `.ics` feeds and emails opted-in people when a game changes.
It is deployed as Docker containers (web + scheduler) behind nginx on a droplet.

## Commands

```sh
uv sync                                   # install (Python 3.10+)
uv run pytest                             # all tests; no network needed
uv run sydsocial-ics URL [-o FILE]        # CLI
FLASK_SECRET_KEY=dev uv run flask --app sydsocial_ics.web run --debug   # web app; emails go to the log
uv run flask --app sydsocial_ics.web check-fixtures   # one alert check
docker compose up -d --build              # production-like stack (needs .env, see .env.example)
```

## Layout

- `src/sydsocial_ics/`: `scraper.py` (fetch + parse), `models.py` (`Team`/`Game`, JSON, keys),
  `ical.py` (calendar), `changes.py` (diff, alert window, settle signature), `cli.py`
- `src/sydsocial_ics/web/`: `__init__.py` (`create_app`, config defaults), `views.py`
  (routes), `alerts.py` (sign-up, confirm, `check_fixtures`), `db.py` (**all SQL**),
  `teams.py` (cache), `tokens.py`, `mail.py`, `commands.py` (flask CLI), `templates/`, `static/`
- `tests/`: `fixtures/` holds trimmed copies of real team pages; `test_web.py` uses a
  `FakeSite` instead of the network
- `docs/`: `web-app.md`, `deployment.md`, `compliance.md`, `decisions.md`
- `Dockerfile`, `compose.yaml`, `.env.example`. nginx config comes in two flavours:
  - nginx on the host: `deploy/nginx/sydsocial-ics.conf`;
  - nginx in another Compose project: `compose.proxy.yaml` plus `deploy/nginx/docker/`.

  Keep them in step.

## Rules that are easy to break

- **Only fetch the official site.** Build URLs with `scraper.team_url(slug)`, and get slugs
  from `parse_team_slug()` or the `slug` route converter. Never fetch a user-supplied URL (SSRF).
- **Game identity is the round key** (`Team.keyed_games()`). Calendar UIDs and change
  detection both depend on it; changing the scheme duplicates events in people's calendars
  and sends bogus alerts.
- **Times are Australia/Sydney `ZoneInfo`.** `Game.from_dict` restores the zone after JSON;
  keep it that way or feeds lose their TZID.
- **All SQL goes in `web/db.py`.** New columns go in `SCHEMA` *and* `MIGRATIONS`, so existing
  databases are upgraded. Several gunicorn workers and the scheduler share the file.
- **Email is regulated** (see `docs/compliance.md`):
  - every email includes `emails/_footer.txt` (who sent it, contact, privacy link);
  - alerts carry unsubscribe links and the `List-Unsubscribe` header;
  - confirm and unsubscribe links show a button on GET and act only on POST;
  - double opt-in, sign-up throttles and retention clean-up stay in place;
  - don't log email addresses (only dev-mode mail logging prints them).

  If behaviour visible to subscribers changes, update `/privacy`, the email copy and
  `compliance.md` to match.
- **Email volume controls** (alert window, settling, one email per person, circuit
  breaker) live in `alerts.check_fixtures` and `changes.py`. Only changes that were
  actually sent go into the baseline (`accept_changes`).
- **Tests use fixed times and no network.** Pass `now=` to `check_fixtures`/`diff_fixtures`,
  use the `deliver()` helper (two checks, `SETTLE` apart), and stub fetching with `FakeSite`.
  Never put real people's email addresses in tests or fixtures.

## Documentation and workflow

- Update docs in the same change as the code: settings go in the table in
  `docs/web-app.md#configuration` and in `.env.example`; operational steps in
  `docs/deployment.md`; design choices as a new numbered entry at the end of
  `docs/decisions.md`.
- Work on feature branches, not `main`. Never commit `.env`, databases or generated `.ics` files.
- The code is proprietary (all rights reserved; see `LICENSE`). Don't add code or
  dependencies under copyleft licences (GPL/AGPL) without asking. Keep dependencies
  permissively licensed.
