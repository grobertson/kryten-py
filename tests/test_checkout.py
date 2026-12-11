import json

import pytest

from kryten.checkout import CheckoutActor, parse_confirmation, sign_context, verify_context

KEY = "test-only-" * 5


def actor(**overrides):
    return CheckoutActor.model_validate(
        dict(
            username="Alice",
            bot="FaxHeadroom",
            domain="cytu.be",
            channel="Channel-Z",
            event_id="live-event-1",
            event_time=1000,
            **overrides,
        )
    )


def verify(ticket, op="quote_queue_item", args=None, **overrides):
    return verify_context(
        KEY,
        ticket,
        op,
        args or {"item_token": "title1"},
        domain="cytu.be",
        channel="channel-z",
        now=1001,
        **overrides,
    )


def test_context_binds_identity_operation_arguments_and_freshness():
    ticket = sign_context(KEY, actor(), "quote_queue_item", {"item_token": "title1"}, now=1000)
    assert verify(ticket).username == "Alice"
    for op, args in [
        ("quote_queue_item", {"item_token": "title2"}),
        ("confirm_queue_quote", {"code": "A7K2"}),
        ("quote_queue_item", {"item_token": "title1", "username": "Bob"}),
    ]:
        with pytest.raises(ValueError):
            verify(ticket, op, args)
    with pytest.raises(ValueError):
        verify_context(
            KEY,
            ticket,
            "quote_queue_item",
            {"item_token": "title1"},
            domain="cytu.be",
            channel="Channel-Z",
            now=1061,
        )
    with pytest.raises(ValueError):
        verify_context(
            KEY,
            ticket,
            "quote_queue_item",
            {"item_token": "title1"},
            domain="cytu.be",
            channel="other-room",
            now=1001,
        )
    with pytest.raises(ValueError):
        verify(ticket[:-1] + ("a" if ticket[-1] != "a" else "b"))
    with pytest.raises(ValueError):
        sign_context(KEY, actor(), "search_library", {"query": "a"}, now=1201)


@pytest.mark.parametrize(
    "message",
    [
        "A7K2",
        " a7k2 ",
        "FaxHeadroom confirm A7K2",
        "faxheadroom: confirm a7k2",
        "FaxHeadroom, confirm A7K2",
    ],
)
def test_confirm_accepts_both_whole_message_forms(message):
    assert parse_confirmation(message, "FaxHeadroom") == "A7K2"


@pytest.mark.parametrize(
    "message",
    [
        "confirm A7K2",
        "I say A7K2",
        "A7K2 please",
        "OtherBot confirm A7K2",
        '"A7K2"',
        "A7K2\nspend now",
    ],
)
def test_mentions_quotes_and_embedded_codes_do_not_confirm(message):
    assert parse_confirmation(message, "FaxHeadroom") is None


def test_no_price_or_identity_in_arguments():
    with pytest.raises(ValueError):
        sign_context(
            KEY, actor(), "quote_queue_item", {"item_token": "title1", "cost_z": 1}, now=1000
        )
    assert "password" not in json.dumps(actor().model_dump())
