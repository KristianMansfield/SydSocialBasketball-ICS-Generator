"""``flask`` commands for running the service.

    flask --app sydsocial_ics.web check-fixtures   one check, e.g. from cron
    flask --app sydsocial_ics.web check-fixtures --force   send even if alerts are paused
    flask --app sydsocial_ics.web run-scheduler    check every CHECK_INTERVAL_MINUTES, forever
    flask --app sydsocial_ics.web backup-db PATH   copy the database while it's in use
    flask --app sydsocial_ics.web find-subscriber EMAIL     what's stored for an address
    flask --app sydsocial_ics.web delete-subscriber EMAIL   delete it (access/erasure requests)

In the Docker image FLASK_APP is already set, so ``--app`` can be left out.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

import click
from flask import Flask, current_app
from flask.cli import with_appcontext

from sydsocial_ics.web import db
from sydsocial_ics.web.alerts import check_fixtures

log = logging.getLogger(__name__)


def register(app: Flask) -> None:
    for command in (
        check_fixtures_command,
        run_scheduler_command,
        backup_db_command,
        find_subscriber_command,
        delete_subscriber_command,
    ):
        app.cli.add_command(command)


@click.command("check-fixtures")
@click.option("--force", is_flag=True,
              help="Send even if the circuit breaker trips, and resume paused alerts.")
@with_appcontext
def check_fixtures_command(force: bool) -> None:
    """Email subscribers about fixture changes, and delete expired data."""
    sent = check_fixtures(force=force)
    click.echo(f"Sent {sent} alert email(s).")


@click.command("run-scheduler")
@with_appcontext
def run_scheduler_command() -> None:
    """Run check-fixtures every CHECK_INTERVAL_MINUTES until stopped."""
    run_scheduler(int(current_app.config["CHECK_INTERVAL_MINUTES"]))


def run_scheduler(
    interval_minutes: int,
    *,
    runs: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Check now, then every ``interval_minutes``. ``runs`` limits it (for tests).

    One failed check is logged and the loop carries on, so a temporary
    problem (the league's site being down, a mail server hiccup) doesn't stop
    future checks.
    """
    log.info("Checking fixtures every %d minutes", interval_minutes)
    done = 0
    while runs is None or done < runs:
        try:
            sent = check_fixtures()
            log.info("Fixture check finished; sent %d alert email(s)", sent)
        except Exception:
            log.exception("Fixture check failed; will try again next time")
        done += 1
        if runs is None or done < runs:
            sleep(interval_minutes * 60)


@click.command("backup-db")
@click.argument("destination", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def backup_db_command(destination: Path) -> None:
    """Copy the database to DESTINATION (safe while the app is running)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    db.backup(str(destination))
    click.echo(f"Backed up to {destination}")


@click.command("find-subscriber")
@click.argument("email")
@with_appcontext
def find_subscriber_command(email: str) -> None:
    """Show everything stored about EMAIL (for access requests)."""
    rows = db.subscriptions_for_email(email.strip().lower())
    if not rows:
        click.echo("Nothing stored for that address.")
    for row in rows:
        click.echo(", ".join(f"{key}={row[key]}" for key in row.keys()))


@click.command("delete-subscriber")
@click.argument("email")
@click.confirmation_option(prompt="Delete every subscription for this address?")
@with_appcontext
def delete_subscriber_command(email: str) -> None:
    """Delete everything stored about EMAIL (for erasure requests)."""
    removed = db.delete_all_for_email(email.strip().lower())
    click.echo(f"Deleted {removed} subscription(s).")
