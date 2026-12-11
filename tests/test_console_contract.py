"""Focused fixtures for the version-1 Robot Console request/reply contract."""

import pytest
from kryten.console_contract import (
    ROBOT_CONSOLE_COMMAND_SUBJECT,
    ConsoleLiveUserRequest,
    ConsoleSendPmRequest,
    confirmed_console_pm_dispatch,
    parse_console_live_user_reply,
    parse_console_robot_request,
)
from kryten.exceptions import KrytenValidationError
from kryten.subject_builder import build_command_subject


def test_console_robot_subject_uses_existing_unified_command_subject() -> None:
    assert ROBOT_CONSOLE_COMMAND_SUBJECT == build_command_subject("robot")
    assert ROBOT_CONSOLE_COMMAND_SUBJECT == "kryten.robot.command"


def test_console_requests_are_strict_version_one_command_envelopes() -> None:
    live_request = {
        "service": "robot",
        "command": "console.live_user",
        "domain": "cytu.be",
        "channel": "fixture",
        "username": "Alice",
    }

    parsed = parse_console_robot_request(live_request)

    assert isinstance(parsed, ConsoleLiveUserRequest)
    assert parsed.model_dump() == live_request
    with pytest.raises(KrytenValidationError):
        parse_console_robot_request({**live_request, "unexpected": True})


def test_live_user_reply_requires_matching_scope_and_typed_rank() -> None:
    request = ConsoleLiveUserRequest(
        service="robot",
        command="console.live_user",
        domain="cytu.be",
        channel="fixture",
        username="Alice",
    )
    reply = {
        "service": "robot",
        "command": "console.live_user",
        "success": True,
        "domain": "cytu.be",
        "channel": "fixture",
        "data": {"status": "online", "username": "Alice", "rank": 3},
    }

    result = parse_console_live_user_reply(request, reply)

    assert result.status == "online"
    assert result.username == "Alice"  # type: ignore[attr-defined]
    assert result.rank == 3  # type: ignore[attr-defined]
    with pytest.raises(KrytenValidationError):
        parse_console_live_user_reply(request, {**reply, "channel": "other"})
    with pytest.raises(KrytenValidationError):
        parse_console_live_user_reply(
            request,
            {
                **reply,
                "data": {"status": "online", "username": "Mallory", "rank": 3},
            },
        )
    with pytest.raises(KrytenValidationError):
        parse_console_live_user_reply(
            request,
            {
                **reply,
                "data": {"status": "online", "username": "Alice", "rank": "3"},
            },
        )


def test_live_user_offline_and_unavailable_are_distinct_valid_results() -> None:
    request = ConsoleLiveUserRequest(
        service="robot",
        command="console.live_user",
        domain="cytu.be",
        channel="fixture",
        username="Alice",
    )

    for status in ("offline", "unavailable"):
        reply = {
            "service": "robot",
            "command": "console.live_user",
            "success": True,
            "domain": "cytu.be",
            "channel": "fixture",
            "data": {"status": status},
        }
        assert parse_console_live_user_reply(request, reply).status == status


def test_only_matching_sent_reply_confirms_pm_dispatch() -> None:
    request = ConsoleSendPmRequest(
        service="robot",
        command="console.send_pm",
        domain="cytu.be",
        channel="fixture",
        username="Alice",
        message="fixture OTP",
    )
    reply = {
        "service": "robot",
        "command": "console.send_pm",
        "success": True,
        "domain": "cytu.be",
        "channel": "fixture",
        "data": {"status": "sent"},
    }

    assert confirmed_console_pm_dispatch(request, reply) is True
    assert confirmed_console_pm_dispatch(request, {**reply, "domain": "other"}) is False
    assert (
        confirmed_console_pm_dispatch(request, {**reply, "data": {"status": "unavailable"}})
        is False
    )
    assert (
        confirmed_console_pm_dispatch(
            request,
            {
                **reply,
                "success": False,
                "error": "dispatch failed",
                "data": {},
            },
        )
        is False
    )
