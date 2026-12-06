"""Signed tokens for the links in emails (docs/decisions.md, #6).

A token names a subscription and its email address, signed with SECRET_KEY,
so links can't be forged or pointed at someone else's subscription. The email
is included so that a link can't act on a newer subscription that happens to
reuse a deleted row's id.
"""

from __future__ import annotations

from flask import current_app
from itsdangerous import BadSignature, URLSafeTimedSerializer

CONFIRM = "confirm"
UNSUBSCRIBE = "unsubscribe"
CONFIRM_MAX_AGE = 7 * 24 * 60 * 60  # seconds


def _serializer(purpose: str) -> URLSafeTimedSerializer:
    # The salt keeps a confirm token from being usable as an unsubscribe token.
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=purpose)


def make_token(purpose: str, sub_id: int, email: str) -> str:
    return _serializer(purpose).dumps({"id": sub_id, "email": email})


def read_token(purpose: str, token: str) -> tuple[int, str] | None:
    """The (subscription id, email) in ``token``, or None if invalid or expired."""
    max_age = CONFIRM_MAX_AGE if purpose == CONFIRM else None
    try:
        data = _serializer(purpose).loads(token, max_age=max_age)
        return int(data["id"]), str(data["email"])
    except (BadSignature, KeyError, TypeError, ValueError):
        return None
