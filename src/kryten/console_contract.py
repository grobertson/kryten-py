"""Version 1 wire contracts for scoped Robot-backed Console authorization.

These types define the request/reply boundary only. Transport methods belong in
the follow-on Robot/client work so this module cannot perform a NATS request or
turn a stale state lookup into an authorization decision.
"""

from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from kryten.exceptions import KrytenValidationError
from kryten.subject_builder import build_command_subject

CONSOLE_PROTOCOL_VERSION = 1
ROBOT_CONSOLE_COMMAND_SUBJECT = build_command_subject("robot")


class _ConsoleContractModel(BaseModel):
    """Strict, immutable wire value."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ConsoleLiveUserRequest(_ConsoleContractModel):
    """Request a fresh user result from the Robot for one channel."""

    service: Literal["robot"]
    command: Literal["console.live_user"]
    domain: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    username: str = Field(min_length=1)


class ConsoleSendPmRequest(_ConsoleContractModel):
    """Request confirmed CyTube socket dispatch of one private message."""

    service: Literal["robot"]
    command: Literal["console.send_pm"]
    domain: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    username: str = Field(min_length=1)
    message: str = Field(min_length=1)


ConsoleRobotRequest: TypeAlias = Annotated[
    ConsoleLiveUserRequest | ConsoleSendPmRequest, Field(discriminator="command")
]


class ConsoleLiveUserOnline(_ConsoleContractModel):
    status: Literal["online"]
    username: str = Field(min_length=1)
    rank: int = Field(ge=0)


class ConsoleLiveUserOffline(_ConsoleContractModel):
    status: Literal["offline"]


class ConsoleLiveUserUnavailable(_ConsoleContractModel):
    status: Literal["unavailable"]


ConsoleLiveUserResult: TypeAlias = Annotated[
    ConsoleLiveUserOnline | ConsoleLiveUserOffline | ConsoleLiveUserUnavailable,
    Field(discriminator="status"),
]


class ConsoleLiveUserReply(_ConsoleContractModel):
    """Successful request/reply envelope for a fresh roster lookup."""

    service: Literal["robot"]
    command: Literal["console.live_user"]
    success: Literal[True]
    domain: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    data: ConsoleLiveUserResult


class ConsolePmSent(_ConsoleContractModel):
    status: Literal["sent"]


class ConsoleSendPmReply(_ConsoleContractModel):
    """Successful reply after the Robot confirms a CyTube socket emit."""

    service: Literal["robot"]
    command: Literal["console.send_pm"]
    success: Literal[True]
    domain: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    data: ConsolePmSent | ConsoleLiveUserUnavailable


class ConsoleRobotErrorReply(_ConsoleContractModel):
    """Standard command failure; this value never confirms dispatch."""

    service: Literal["robot"]
    command: Literal["console.live_user", "console.send_pm"]
    success: Literal[False]
    domain: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    error: str = Field(min_length=1)


ConsoleRobotReply: TypeAlias = ConsoleLiveUserReply | ConsoleSendPmReply | ConsoleRobotErrorReply

_CONSOLE_REQUEST_ADAPTER: TypeAdapter[ConsoleRobotRequest] = TypeAdapter(ConsoleRobotRequest)
_CONSOLE_LIVE_USER_REPLY_ADAPTER: TypeAdapter[ConsoleLiveUserReply] = TypeAdapter(
    ConsoleLiveUserReply
)
_CONSOLE_SEND_PM_REPLY_ADAPTER: TypeAdapter[ConsoleSendPmReply] = TypeAdapter(ConsoleSendPmReply)


def parse_console_robot_request(payload: object) -> ConsoleRobotRequest:
    """Validate an untrusted request without performing transport I/O."""

    try:
        return _CONSOLE_REQUEST_ADAPTER.validate_python(payload)
    except ValidationError as exc:
        raise KrytenValidationError("Invalid Console Robot request") from exc


def _validate_reply_identity(
    request: ConsoleLiveUserRequest | ConsoleSendPmRequest,
    reply: ConsoleLiveUserReply | ConsoleSendPmReply,
) -> None:
    if (
        reply.command != request.command
        or reply.domain != request.domain
        or reply.channel != request.channel
    ):
        raise KrytenValidationError("Console Robot reply identity does not match request")


def parse_console_live_user_reply(
    request: ConsoleLiveUserRequest, payload: object
) -> ConsoleLiveUserResult:
    """Return a typed fresh-roster result after strict identity validation."""

    try:
        reply = _CONSOLE_LIVE_USER_REPLY_ADAPTER.validate_python(payload)
        _validate_reply_identity(request, reply)
    except ValidationError as exc:
        raise KrytenValidationError("Invalid Console live-user reply") from exc
    if (
        reply.data.status == "online"
        and reply.data.username.casefold() != request.username.casefold()
    ):
        raise KrytenValidationError("Console live-user reply username does not match request")
    return reply.data


def confirmed_console_pm_dispatch(request: ConsoleSendPmRequest, payload: object) -> bool:
    """Return true only for a matching, successful Robot PM dispatch reply."""

    try:
        reply = _CONSOLE_SEND_PM_REPLY_ADAPTER.validate_python(payload)
        _validate_reply_identity(request, reply)
    except (KrytenValidationError, ValidationError):
        return False
    return reply.data.status == "sent"


__all__ = [
    "CONSOLE_PROTOCOL_VERSION",
    "ROBOT_CONSOLE_COMMAND_SUBJECT",
    "ConsoleLiveUserOffline",
    "ConsoleLiveUserOnline",
    "ConsoleLiveUserReply",
    "ConsoleLiveUserRequest",
    "ConsoleLiveUserResult",
    "ConsoleLiveUserUnavailable",
    "ConsolePmSent",
    "ConsoleRobotErrorReply",
    "ConsoleRobotReply",
    "ConsoleRobotRequest",
    "ConsoleSendPmReply",
    "ConsoleSendPmRequest",
    "confirmed_console_pm_dispatch",
    "parse_console_live_user_reply",
    "parse_console_robot_request",
]
