# Web app

A small Flask app that lets anyone:

1. paste their team's page link and see the fixture,
2. download it as an `.ics` file, or subscribe to it by URL so their calendar stays up to
   date,
3. answer "Would you like me to tell you if the fixture changes?" and leave an email
   address, to be emailed whenever a game is added, cancelled or moved.

Why it is built this way is recorded in [decisions.md](decisions.md).

## Running it locally

```sh
uv sync
FLASK_SECRET_KEY=dev uv run flask --app sydsocial_ics.web run --debug
```

Open <http://127.0.0.1:5000>. With no mail server configured, emails (including the
confirmation link) are printed to the terminal, so you can go through the whole sign-up
flow without sending anything.

To try change alerts locally, sign up and confirm, then run:

```sh
FLASK_SECRET_KEY=dev FLASK_PUBLIC_URL=http://127.0.0.1:5000 \
  uv run flask --app sydsocial_ics.web check-fixtures
```

Use the same `FLASK_SECRET_KEY` for the server and the command, or the links in emails won't
work.

## How it fits together

```
src/sydsocial_ics/
  scraper.py      fetch + parse a team page (shared with the CLI)
  ical.py         build the .ics (shared with the CLI)
  changes.py      diff two versions of a fixture, describe changes in words
  models.py       Team / Game, their JSON form, and stable per-game keys
  web/
    __init__.py   create_app(): config, logging, URL converter, blueprint
    views.py      the routes below
    teams.py      get a team: SQLite cache first, then the site
    alerts.py     sign-up rules, confirmation, `flask check-fixtures`
    db.py         SQLite schema and every query
    tokens.py     signed confirm/unsubscribe links
    mail.py       SMTP sending (or logging, in development)
    templates/    pages, plus emails/ for the plain-text emails
    static/       style.css and team.js (the download prompt)
```

### Routes

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/` | Paste a team link. `?team=<link>` redirects to the team page. |
| GET | `/team/<slug>` | The fixture, download and subscribe buttons, and the alerts prompt |
| GET | `/team/<slug>.ics` | The calendar feed. Calendar apps subscribe to this URL. `?download=1` sends it as a file download. |
| GET, POST | `/team/<slug>/alerts` | The email sign-up form (also used when JavaScript is off) |
| GET, POST | `/confirm/<token>` | GET asks "Yes, send me alerts?"; POST confirms |
| GET, POST | `/unsubscribe/<token>` | GET asks (this team, or all teams for that address); POST unsubscribes. Also the one-click target for mail apps, which stops just that team. |
| GET | `/privacy` | What is stored, why, for how long, and how to get it deleted |

A slug is the last part of a team page URL, e.g. `short-kings-13`. Only
`sydneysocialbasketball.com.au` team pages are ever fetched.

### The "tell me if it changes" prompt

On the team page, clicking **Download .ics** starts the download and then opens a dialog:
"Would you like me to tell you if the fixture changes?" **Yes, tell me** shows an email
field in the same dialog; **No thanks** closes it. The "Email me if the fixture changes"
link opens the same dialog at the email step. Without JavaScript, that link goes to the
standalone `/team/<slug>/alerts` page instead.

### Email alerts, step by step

1. Someone submits their email. A *pending* subscription is stored and a confirmation email
   is sent. The page always says "Check your inbox", whether or not the address was already
   signed up, so the form can't be used to find out who is subscribed.
2. They open the link and press the button. The subscription is confirmed. If they are the
   team's first confirmed subscriber, the current fixture is saved as the team's *baseline*.
3. `flask check-fixtures` (run every 30 minutes by the scheduler) fetches each team that
   has confirmed subscribers and compares it with the baseline, looking for games not yet
   played that were added, cancelled or moved (time, court or opponent). Score updates
   don't count. A change is then emailed only when it passes three checks
   (see [Keeping email volume down](#keeping-email-volume-down)):
   - **Due:** the game is within `ALERT_WINDOW_HOURS` (48) of starting, before or after the
     change. Changes to later games wait until then.
   - **Settled:** the change has looked the same for `ALERT_SETTLE_MINUTES` (30). This
     check is skipped for games less than 3 hours away.
   - **Sane:** the run isn't tripping the circuit breaker.
4. Each subscriber gets **one** email covering every team of theirs that changed. Only the
   changes that were sent are written into the baseline; anything still waiting is found
   again on a later check.
5. Every alert has a per-team unsubscribe link (plus "stop all" for people following several
   teams) and a `List-Unsubscribe` header. It also says who sent it and why the person is
   getting it. Unsubscribing deletes the row.
6. Each `check-fixtures` run also deletes unconfirmed sign-ups older than 7 days, and every
   subscription for a team whose last game was more than 14 days ago.

Consent, privacy and retention are covered in [compliance.md](compliance.md).

Limits on sign-ups: no second confirmation email for the same address and team within an
hour, at most 5 confirmation emails per address per day, and a honeypot field for bots.

### Keeping email volume down

The calendar subscription is the main way to stay up to date: it reflects every change with
no email at all, so the team page leads with **Subscribe**, and the alert prompt and emails
point people to it. Email is the safety net for people who downloaded a file or don't check
their calendar, and it is rationed:

| Control | Setting | Effect |
| --- | --- | --- |
| Alert window | `ALERT_WINDOW_HOURS=48` | A change is emailed once, about 2 days before the game, however many times it was edited before that. Short-notice changes go straight away. `0` emails every change as soon as it settles. |
| Settling | `ALERT_SETTLE_MINUTES=30` | A draw edited in several steps gives one email with the final result. |
| One email per person | (always on) | Following three teams that all change means one email, not three. |
| Circuit breaker | `MAX_ALERT_EMAILS_PER_RUN=100`, `MAX_CHANGED_TEAMS_SHARE=0.5` | If a check would send more than 100 emails, or more than half the followed teams (when there are at least 4) changed at once, nothing is sent. Alerts are paused and the operator is emailed once at `CONTACT_EMAIL`. |

**When alerts are paused**, every check skips sending until the operator decides. Look at
the changes listed in the "Fixture alerts paused" email (or the scheduler's log), then:

- If they are real (e.g. a venue closed and the whole draw moved), run
  `flask check-fixtures --force`. It sends them and resumes alerts.
- If they come from a parsing problem (e.g. the league's site changed its layout), fix the
  scraper, deploy, then run `flask check-fixtures --force`. With the fixture parsing
  correctly again there's nothing to send, and alerts resume.

Retention clean-up keeps running while alerts are paused.

### Data stored

SQLite, at `instance/sydsocial.sqlite3` by default:

- `teams`: the latest fetch of each team someone has viewed (a cache, reused for
  `CACHE_MINUTES`), the baseline used for change alerts, and a fingerprint of any changes
  waiting to settle.
- `state`: the service's own flags, currently just whether alerts are paused and why.
- `subscriptions`: email, team slug, when it was created, when the confirmation was sent,
  and when it was confirmed. Nothing else is stored about people, and rows are deleted on
  the schedule in [compliance.md](compliance.md#retention).

To handle an access or deletion request for an address, use `flask find-subscriber EMAIL`
and `flask delete-subscriber EMAIL` (see [Commands](#commands)). To see everyone who is
subscribed: `sqlite3 instance/sydsocial.sqlite3 "select * from subscriptions"`.

## Configuration

Settings are environment variables prefixed with `FLASK_`:

| Variable | Default | Meaning |
| --- | --- | --- |
| `FLASK_SECRET_KEY` | (required) | Signs the links in emails. Use a long random value and keep it stable: changing it breaks links already sent. Generate one with `python -c 'import secrets; print(secrets.token_urlsafe(32))'`. |
| `FLASK_PUBLIC_URL` | (request host) | The site's public address, e.g. `https://fixtures.example.com`. Used in email links and the subscribe URL. **Required** for `check-fixtures` and when running behind a proxy. |
| `FLASK_DATABASE` | `instance/sydsocial.sqlite3` | SQLite file path |
| `FLASK_CACHE_MINUTES` | `15` | How long a fetched team page is reused |
| `FLASK_CHECK_INTERVAL_MINUTES` | `30` | How often `run-scheduler` checks for changes |
| `FLASK_ALERT_WINDOW_HOURS` | `48` | Email about a game's changes only within this many hours of it; `0` for straight away |
| `FLASK_ALERT_SETTLE_MINUTES` | `30` | How long a change must stay the same before it's emailed |
| `FLASK_MAX_ALERT_EMAILS_PER_RUN` | `100` | Circuit breaker: pause instead of sending more than this in one check |
| `FLASK_MAX_CHANGED_TEAMS_SHARE` | `0.5` | Circuit breaker: pause if more than this share of followed teams change at once (with at least 4 followed) |
| `FLASK_PROXY_COUNT` | `0` | Reverse proxies in front of the app whose `X-Forwarded-*` headers to trust. `compose.yaml` sets it to 1 for nginx. Leave at 0 if the app is reachable directly. |
| `FLASK_MAIL_SERVER` | (unset) | SMTP host. Unset means emails are logged, not sent. |
| `FLASK_MAIL_PORT` | `587` | SMTP port |
| `FLASK_MAIL_SECURITY` | `starttls` | `starttls`, `ssl` (usually port 465) or `none` |
| `FLASK_MAIL_USERNAME` / `FLASK_MAIL_PASSWORD` | (unset) | SMTP login |
| `FLASK_MAIL_FROM` | `Sydney Social fixtures <fixtures@localhost>` | The From address |
| `FLASK_OPERATOR_NAME` | (unset) | Your name or organisation, shown in every email and page footer. **Required** once `MAIL_SERVER` is set. |
| `FLASK_CONTACT_EMAIL` | the `MAIL_FROM` address | Where people can reach you, shown alongside it |

## Deploying

The supported setup is Docker Compose behind nginx: see [deployment.md](deployment.md). In
short, the app needs a public HTTPS address (calendar apps fetch subscribed feeds from their
own servers), a WSGI server (gunicorn, in the image), persistent storage for the SQLite
file, an SMTP account, and something to run the change check on a schedule (the
`scheduler` container).

## Commands

| Command | What it does |
| --- | --- |
| `flask check-fixtures` | One change check plus retention clean-up |
| `flask check-fixtures --force` | The same, sending even if the circuit breaker trips, and resuming paused alerts |
| `flask run-scheduler` | The above every `CHECK_INTERVAL_MINUTES`, forever (used by the scheduler container) |
| `flask backup-db PATH` | Safe copy of the database while the app is running |
| `flask find-subscriber EMAIL` | Everything stored for an address (access requests) |
| `flask delete-subscriber EMAIL` | Delete it (erasure requests) |

Outside Docker, add `--app sydsocial_ics.web` after `flask`.

## Known gaps and next steps

- **Seasons.** Each season is a new team page (`short-kings-13` → `-14`), so feeds and alerts
  stop at the end of a season, and people need to sign up again. A later version could spot
  the next season's page and offer to move people over.
- **No IP-based rate limiting.** The sign-up limits above are per address. Before going
  public, add rate limiting at the reverse proxy or with Flask-Limiter.
- **No CSRF tokens on forms.** A forged sign-up can at most trigger one confirmation email
  (double opt-in), and unsubscribing needs a signed token. Revisit if logged-in features
  are ever added.
- **One team per feed.** A combined feed for several teams (e.g. everything you play in)
  would be a natural addition; `build_calendar()` already supports it.
- **No priority for big changes.** A change to a game three weeks away waits for the
  window even if it's a cancellation; subscribers to the calendar see it at once.
- **Bounces aren't handled.** Addresses that hard-bounce should be removed; most SMTP
  providers can report them by webhook.
- The download prompt (`team.js`) has not been exercised by automated browser tests. The
  server side is covered by `tests/test_web.py`.
