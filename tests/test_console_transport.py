"""Transport behavior for the frozen version-1 Robot Console methods."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from kryten.client import KrytenClient
from kryten.console_contract import ROBOT_CONSOLE_COMMAND_SUBJECT

CONFIG = {
    "nats": {"servers": ["nats://localhost:4222"]},
    "channels": [{"domain": "cytu.be", "channel": "alpha"}],
    "service": {"name": "test-gateway"},
}


def _client() -> KrytenClient:
    client = KrytenClient(CONFIG, logger=MagicMock())
    client.nats_request = AsyncMock()  # type: ignore[method-assign]
    client._throttle_chat = AsyncMock()  # type: ignore[method-assign]
    return client


def _live_request(channel: str = "alpha") -> dict:
    return {
        "service": "robot",
        "command": "console.live_user",
        "domain": "cytu.be",
        "channel": channel,
        "username": "Alice",
    }


def _live_reply(**overrides) -> dict:
    reply = {
        **_live_request(),
        "success": True,
        "data": {"status": "online", "username": "Alice", "rank": 3},
    }
    reply.pop("username")
    reply.pop("service")
    reply["service"] = "robot"
    reply.update(overrides)
    return reply


@pytest.mark.asyncio
async def test_get_live_user_uses_existing_robot_subject_and_returns_typed_rank() -> None:
    client = _client()
    client.nats_request.return_value = _live_reply()  # type: ignore[attr-defined]

    result = await client.get_live_user("alpha", "Alice", domain="cytu.be", timeout=1.25)

    assert result.status == "online"
    assert result.username == "Alice"  # type: ignore[attr-defined]
    assert result.rank == 3  # type: ignore[attr-defined]
    client.nats_request.assert_awaited_once_with(  # type: ignore[attr-defined]
        ROBOT_CONSOLE_COMMAND_SUBJECT, _live_request(), 1.25
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["offline", "unavailable"])
async def test_get_live_user_preserves_fail_closed_status(status: str) -> None:
    client = _client()
    client.nats_request.return_value = {  # type: ignore[attr-defined]
        "service": "robot",
        "command": "console.live_user",
        "success": True,
        "domain": "cytu.be",
        "channel": "alpha",
        "data": {"status": status},
    }

    result = await client.get_live_user("alpha", "Alice", domain="cytu.be")

    assert result.status == status


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutate",
    [
        lambda reply: {**reply, "domain": "cytu.be.invalid"},
        lambda reply: {**reply, "channel": "beta"},
        lambda reply: {**reply, "command": "console.send_pm"},
        lambda reply: {
            **reply,
            "data": {"status": "online", "username": "Mallory", "rank": 3},
        },
        lambda reply: {
            **reply,
            "data": {"status": "online", "username": "Alice", "rank": "3"},
        },
        lambda reply: {**reply, "unexpected": True},
    ],
)
async def test_get_live_user_rejects_mismatched_or_malformed_reply(mutate) -> None:
    client = _client()
    client.nats_request.return_value = mutate(_live_reply())  # type: ignore[attr-defined]

    result = await client.get_live_user("alpha", "Alice", domain="cytu.be")

    assert result.status == "unavailable"


@pytest.mark.asyncio
async def test_get_live_user_maps_transport_failure_to_unavailable() -> None:
    client = _client()
    client.nats_request.side_effect = TimeoutError("timed out")  # type: ignore[attr-defined]

    result = await client.get_live_user("alpha", "Alice", domain="cytu.be")

    assert result.status == "unavailable"


def _pm_request() -> dict:
    return {
        "service": "robot",
        "command": "console.send_pm",
        "domain": "cytu.be",
        "channel": "alpha",
        "username": "Alice",
        "message": "123456",
    }


def _pm_reply(status: str = "sent") -> dict:
    return {
        "service": "robot",
        "command": "console.send_pm",
        "success": True,
        "domain": "cytu.be",
        "channel": "alpha",
        "data": {"status": status},
    }


@pytest.mark.asyncio
async def test_send_pm_confirmed_requires_matching_sent_reply() -> None:
    client = _client()
    client.nats_request.return_value = _pm_reply()  # type: ignore[attr-defined]

    confirmed = await client.send_pm_confirmed(
        "alpha", "Alice", "123456", domain="cytu.be", timeout=1.5
    )

    assert confirmed is True
    client.nats_request.assert_awaited_once_with(  # type: ignore[attr-defined]
        ROBOT_CONSOLE_COMMAND_SUBJECT, _pm_request(), 1.5
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [
        _pm_reply("unavailable"),
        {**_pm_reply(), "domain": "other"},
        {**_pm_reply(), "channel": "beta"},
        {**_pm_reply(), "success": False, "error": "not sent"},
        {"not": "a valid reply"},
    ],
)
async def test_send_pm_confirmed_fails_closed_for_non_dispatch_replies(reply) -> None:
    client = _client()
    client.nats_request.return_value = reply  # type: ignore[attr-defined]

    assert await client.send_pm_confirmed("alpha", "Alice", "123456", domain="cytu.be") is False


@pytest.mark.asyncio
async def test_send_pm_confirmed_does_not_log_code_on_transport_failure() -> None:
    secret = "867530"
    client = _client()
    client.nats_request.side_effect = TimeoutError("timed out")  # type: ignore[attr-defined]

    assert await client.send_pm_confirmed("alpha", "Alice", secret, domain="cytu.be") is False
    assert secret not in str(client.logger.method_calls)


@pytest.mark.asyncio
async def test_legacy_send_pm_remains_correlation_only() -> None:
    client = _client()
    client._KrytenClient__send_command = AsyncMock(return_value="correlation-id")

    result = await client.send_pm("alpha", "Alice", "legacy message", domain="cytu.be")

    assert result == "correlation-id"
    client._KrytenClient__send_command.assert_awaited_once_with(
        service="robot",
        type="pm",
        body={"to": "Alice", "msg": "legacy message"},
        domain="cytu.be",
        channel="alpha",
    )
