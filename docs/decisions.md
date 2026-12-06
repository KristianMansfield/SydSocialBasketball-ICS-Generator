# Design decisions

A running log of the choices made while building the web app, and why. Newest last.

## 1. Flask, server-rendered pages

The app is a handful of pages and one form. Flask with Jinja templates keeps it to one small
dependency (it brings `itsdangerous` for signed tokens and `click` for CLI commands) and
needs no JavaScript build step. The download page uses a few lines of plain JavaScript for
the "tell me if it changes" prompt, and works without JavaScript too.

## 2. SQLite for storage

There are two things to store: subscriber emails and a snapshot of each followed team's
fixture. SQLite needs no server, is one file to back up, and is plenty for a social league.
All SQL lives in `web/db.py`, so moving to Postgres later is contained.

## 3. Teams are identified by slug, and only the official site is fetched

Users paste a team URL, but the app keeps only the slug (`short-kings-13`) and always
builds the URL itself as `https://sydneysocialbasketball.com.au/team/<slug>/`. A public
form that fetches whatever URL it is given could be used to make the server request
internal or third-party addresses (server-side request forgery). Building the URL
ourselves rules that out, and slugs are checked against `^[a-z0-9-]+$`.

## 4. Scraped pages are cached

Every page view and calendar refresh would otherwise hit the league's site. Fetched teams
are cached in SQLite for `CACHE_MINUTES` (default 15). Calendar apps poll subscribed feeds
on their own schedule, so this also caps load from subscriptions.

## 5. Double opt-in for email alerts

The form accepts any address, so without confirmation anyone could sign up someone else.
A new signup therefore stays *pending* and gets one confirmation email. Only confirmed
subscribers receive change alerts. Every alert carries an unsubscribe link (and a
`List-Unsubscribe` header). This is also what Australia's Spam Act 2003 expects: consent,
an identified sender and a working unsubscribe.

To keep the form from being used to flood someone's inbox, a pending signup for the same
address and team is not re-sent more than once an hour, no address gets more than 5
confirmation emails a day, and a hidden honeypot field discards naive bot submissions.
The form shows the same "check your inbox" page whatever happened, so it can't be used to
find out whether an address is subscribed.

Unsubscribe links open a page with a button rather than unsubscribing on `GET`, because
some mail scanners follow links in emails automatically.

## 6. Tokens instead of accounts

Confirm and unsubscribe links carry a token signed with the app's `SECRET_KEY`
(`itsdangerous`). There are no accounts or passwords to manage. Confirmation tokens expire
after 7 days; unsubscribe tokens don't expire, so old emails keep working.

## 7. Change detection compares against a stored baseline

Each followed team has a *baseline*: the fixture as it was when subscribers were last told
about it (or when the first person subscribed). A scheduled job, `flask check-fixtures`,
fetches each followed team, compares it with the baseline and, if anything that matters
changed, emails the confirmed subscribers and records what they were told in the baseline.
(Decision 13 refines when that happens.)

The baseline is kept separate from the page cache (decision 4). If the cache were the
comparison point, a page view that refreshed the cache would silently absorb a change
before the job saw it.

Games are matched by round, the same key used for calendar UIDs. A change is reported when
a game is added, removed, or its date/time, court or opponent changes, and only for games
that haven't been played yet. Scores being filled in are not changes.

## 8. Cron runs the change check, not the web process

`flask check-fixtures` is a separate command run by cron (or a systemd timer, or the host's
scheduler). It keeps the web process stateless, avoids duplicate runs when several web
workers are running, and is easy to run by hand.

## 9. Email via SMTP, or printed to the log in development

Mail goes through any SMTP server configured with `MAIL_*` settings. With no `MAIL_SERVER`
set, emails are written to the log instead, so the whole flow can be tried locally without
sending anything.

## 10. The subscription URL is the `.ics` route itself

`/team/<slug>.ics` serves the calendar inline (`text/calendar`) for calendar apps that
subscribe to it, and as a download with `?download=1` for the button. The page offers both
a `webcal://` link (which opens the system calendar app) and the plain `https://` URL to
copy, because Proton Calendar and Google Calendar ask for the URL to be pasted in. The
events' stable UIDs (from the refactor) are what let a subscribed calendar move an event
when a game is rescheduled rather than duplicating it.

## 11. Identify the sender, minimise and expire data

Every page and email names the operator and gives a contact address, and the app won't
start with a real mail server but no `OPERATOR_NAME`: identifying the sender is one of the
Spam Act's three rules, so it shouldn't be possible to forget it. Data is deleted as soon as
it stops being useful: unconfirmed sign-ups after 7 days, everything for a team 14 days
after its season ends. Season-end deletion also keeps the list from quietly growing with
people who no longer play. The unsubscribe page offers "all teams" as well as "this team",
because one person may follow several teams. Details are in [compliance.md](compliance.md).

## 12. One image, two containers, nginx on the host

The Docker image holds the app and gunicorn. Compose runs it twice: `web` (gunicorn) and
`scheduler` (`flask run-scheduler`, a loop with error handling that replaces cron). A loop
in its own container keeps the schedule in the same `docker compose` lifecycle as the app,
and logs both to `docker compose logs`; a host crontab running `check-fixtures` would work
just as well.

Both containers share one SQLite file on a Docker volume. WAL mode and a 10-second busy
timeout let the web workers read while the scheduler writes. That is safe because both
containers are on the same host and the same filesystem. SQLite over a network filesystem
would not be.

nginx stays on the droplet rather than in Compose, because a droplet usually already runs
nginx and certbot for other sites. The app's port is published on `127.0.0.1` only, and the
app trusts exactly one proxy hop (`PROXY_COUNT=1`), so client IPs and HTTPS detection come
from nginx and can't be forged by clients. Per-IP rate limits and security headers live in
nginx too, because that's where they are cheapest to enforce and easiest to tune.

The image installs uv from PyPI rather than copying it from uv's container image, so the
build only needs Docker Hub and PyPI.

## 13. Ration email: calendar first, then window, settle, group, breaker

The subscribed calendar already reflects every change with no email, so it's the primary
offer on the team page, and email is the safety net. Four controls keep that net cheap:

- **Alert window (48 h).** A change is emailed when the affected game is within two days,
  not when it's spotted. This is when the news is useful, and a game edited three times
  over a fortnight produces one email. The baseline only takes in changes that were sent
  (`changes.accept_changes`), so a change waiting for its window is still found later.
  A game moved *away* from the window (tomorrow's game pushed back a month) counts as due,
  because its old time is within the window.
- **Settling (30 min).** A change has to look the same on two checks before it's sent, so
  a draw being edited in several steps gives one email with the final state. It's tracked
  as a fingerprint of the due changes (`changes.signature`); any difference restarts the
  wait. Games less than 3 hours away skip it, since by then a late email is worse than a
  second one.
- **One email per person per check**, covering all their teams, with per-team unsubscribe
  links and a "stop all" link. Its `List-Unsubscribe` header stops everything that email
  covered.
- **Circuit breaker.** More than 100 emails in one check, or more than half of (4+) followed
  teams changing at once, looks like a site redesign or a scraper bug. Nothing is sent, the
  baselines stay as they were, alerts pause, and the operator gets one email.
  `check-fixtures --force` is the deliberate way out. Pausing rather than dropping means a
  real league-wide reschedule isn't lost, only delayed until a human looks.

## 14. Proprietary licence

With the service hosted, the code is now "all rights reserved" instead of MIT, so others
need permission to run or reuse it. The repository can stay public to read. Versions
already published under MIT stay MIT for whoever has them; that can't be undone, which is
why the history was checked before publishing new commits. The package is marked
`Private :: Do Not Upload` so it can't be published to PyPI by accident.

## 15. Also support nginx running in Docker

The operator's droplet already runs nginx in a Compose project (with WordPress and a certbot
container). Rather than fold this app into that project, the two stay separate Compose
projects and share an external `proxy` network, so each can be updated and restarted on
its own. `compose.proxy.yaml` adds the network (selected with `COMPOSE_FILE` in `.env`), and
`deploy/nginx/docker/` holds the server blocks.

nginx resolves the app through Docker's DNS on each request (`resolver 127.0.0.11` and a
variable in `proxy_pass`), not once at startup. Otherwise a stopped fixture container
would stop nginx from starting, taking every other site on the droplet down with it.
The site uses its own certificate, so issuing or renewing it can't disturb the main site's.
