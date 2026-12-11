"""Portable, narrowly scoped contracts for chat-initiated library checkout.

Only trusted event brokers sign context. Model arguments never contain identity,
prices, credentials or authorization. All verifiers use the same canonical bytes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CheckoutOperation = Literal[
    "search_library",
    "quote_queue_item",
    "confirm_queue_quote",
    "cancel_queue_quote",
    "get_queue_request_status",
]
OPERATIONS = frozenset(
    (
        "search_library",
        "quote_queue_item",
        "confirm_queue_quote",
        "cancel_queue_quote",
        "get_queue_request_status",
    )
)
CONTEXT_HEADER = "X-Kryten-Checkout-Context"


class CheckoutArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    query: str | None = Field(default=None, min_length=1, max_length=160)
    item_token: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"
    )
    code: str | None = Field(default=None, pattern=r"^[A-Z2-9]{4}$")


def validate_arguments(operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "search_library": {"query"},
        "quote_queue_item": {"item_token"},
        "confirm_queue_quote": {"code"},
        "cancel_queue_quote": {"code"},
        "get_queue_request_status": set(),
    }
    if operation not in allowed or set(arguments) != allowed[operation]:
        raise ValueError("invalid checkout operation arguments")
    return CheckoutArguments.model_validate(arguments).model_dump(exclude_none=True)


class CheckoutActor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    username: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    bot: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    domain: str = Field(min_length=1, max_length=128)
    channel: str = Field(min_length=1, max_length=128)
    event_id: str = Field(min_length=1, max_length=160)
    event_time: int

    @property
    def owner_key(self) -> tuple[str, str, str, str]:
        return (
            self.username.casefold(),
            self.bot.casefold(),
            self.domain.casefold(),
            self.channel.casefold(),
        )


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def sign_context(
    secret: str,
    actor: CheckoutActor,
    operation: str,
    arguments: dict[str, Any],
    *,
    now: int | None = None,
) -> str:
    if len(secret.encode()) < 32:
        raise ValueError("checkout signing key must contain at least 32 bytes")
    validated = validate_arguments(operation, arguments)
    issued = int(time.time()) if now is None else now
    if not issued - 120 <= actor.event_time <= issued + 5:
        raise ValueError("checkout requires a fresh live event")
    payload = _encode(
        _canonical(
            {
                "v": 1,
                "actor": actor.model_dump(),
                "op": operation,
                "args": hashlib.sha256(_canonical(validated)).hexdigest(),
                "iat": issued,
                "exp": issued + 60,
            }
        )
    )
    return payload + "." + _encode(hmac.digest(secret.encode(), payload.encode(), "sha256"))


def verify_context(
    secret: str,
    ticket: str,
    operation: str,
    arguments: dict[str, Any],
    *,
    domain: str,
    channel: str,
    bot: str | None = None,
    now: int | None = None,
) -> CheckoutActor:
    if len(secret.encode()) < 32 or len(ticket) > 4096:
        raise ValueError("invalid checkout context")
    try:
        payload, signature = ticket.split(".")
        if not hmac.compare_digest(
            _decode(signature), hmac.digest(secret.encode(), payload.encode(), "sha256")
        ):
            raise ValueError("invalid checkout context")
        data = json.loads(_decode(payload))
        actor = CheckoutActor.model_validate(data["actor"])
        clock = int(time.time()) if now is None else now
        digest = hashlib.sha256(_canonical(validate_arguments(operation, arguments))).hexdigest()
        if (
            data["v"] != 1
            or data["op"] != operation
            or data["args"] != digest
            or not data["iat"] - 5 <= clock <= data["exp"]
            or data["exp"] - data["iat"] != 60
            or not clock - 120 <= actor.event_time <= clock + 5
            or actor.domain.casefold() != domain.casefold()
            or actor.channel.casefold() != channel.casefold()
            or (bot is not None and actor.bot.casefold() != bot.casefold())
        ):
            raise ValueError("invalid checkout context")
        return actor
    except (KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("invalid checkout context") from exc


def parse_confirmation(message: str, bot: str) -> str | None:
    """Whole-message matching only; bare codes bypass conversational mention gates."""
    match = re.fullmatch(
        r"(?:" + re.escape(bot) + r"[,:]?\s+confirm\s+)?([A-Z2-9]{4})",
        message.strip(),
        re.IGNORECASE,
    )
    return match.group(1).upper() if match else None
