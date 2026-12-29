"""SoAI - Side-effect-free offline provisioning argument classification [backend/core/bootstrap/provisioning_arguments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PROVISION_INITIAL_USER_OPTION = "--provision-initial-user"
PASSWORD_STDIN_OPTION = "--password-stdin"
PROVISIONING_USAGE_ERROR = (
    "Invalid offline provisioning invocation. Use --provision-initial-user USERNAME "
    "[--password-stdin] [--verbose] without other actions or operands."
)
_VALUE_OPTIONS = frozenset(
    (
        "--reset-user-password",
        "-reset-user-password",
        "reset-user-password",
        PROVISION_INITIAL_USER_OPTION,
        "provision-initial-user",
    )
)
_HELP_OPTIONS = frozenset(("-h", "--help", "help"))
_VERSION_OPTIONS = frozenset(("-version", "--version", "version"))


@dataclass(frozen=True, slots=True)
class ProvisioningArguments:
    action: Literal["provision", "help", "version", "invalid"]
    username: str | None = None
    password_stdin: bool = False
    verbose: bool = False


def unconsumed_cli_arguments(arguments: list[str]) -> list[str]:
    unconsumed: list[str] = []
    expects_value = False
    for token in arguments:
        if expects_value:
            expects_value = False
            if not token.startswith("-"):
                continue
        if token == "--":
            break
        unconsumed.append(token)
        expects_value = token in _VALUE_OPTIONS
    return unconsumed


def information_cli_action(arguments: list[str]) -> Literal["help", "version"] | None:
    unconsumed = unconsumed_cli_arguments(arguments)
    if any(token in _HELP_OPTIONS for token in unconsumed):
        return "help"
    if any(token in _VERSION_OPTIONS for token in unconsumed):
        return "version"
    return None


def parse_provisioning_arguments(arguments: list[str]) -> ProvisioningArguments | None:
    unconsumed = unconsumed_cli_arguments(arguments)
    candidates = (token.partition("=")[0] for token in unconsumed)
    has_candidate = any(
        candidate in {"provision-initial-user", "password-stdin"}
        or candidate.startswith((PROVISION_INITIAL_USER_OPTION, PASSWORD_STDIN_OPTION))
        or (
            candidate.startswith("--")
            and len(candidate) > 2
            and (
                PROVISION_INITIAL_USER_OPTION.startswith(candidate)
                or PASSWORD_STDIN_OPTION.startswith(candidate)
            )
        )
        for candidate in candidates
    )
    if not has_candidate:
        return None
    information = information_cli_action(arguments)
    if information is not None:
        return ProvisioningArguments(information)
    username: str | None = None
    password_stdin = False
    verbose = False
    index = 0
    while index < len(arguments):
        token = arguments[index]
        name, equals, value = token.partition("=")
        if name in {PROVISION_INITIAL_USER_OPTION, "provision-initial-user"}:
            if username is not None:
                return ProvisioningArguments("invalid")
            if equals:
                username = value
            elif index + 1 < len(arguments) and not arguments[index + 1].startswith("-"):
                index += 1
                username = arguments[index]
            else:
                return ProvisioningArguments("invalid")
            if not username:
                return ProvisioningArguments("invalid")
        elif token in {PASSWORD_STDIN_OPTION, "password-stdin"} and not password_stdin:
            password_stdin = True
        elif token in {"--verbose", "-verbose", "verbose"}:
            verbose = True
        else:
            return ProvisioningArguments("invalid")
        index += 1
    if username is None:
        return ProvisioningArguments("invalid")
    return ProvisioningArguments("provision", username, password_stdin, verbose)


__all__ = (
    "PASSWORD_STDIN_OPTION",
    "PROVISION_INITIAL_USER_OPTION",
    "PROVISIONING_USAGE_ERROR",
    "ProvisioningArguments",
    "information_cli_action",
    "parse_provisioning_arguments",
    "unconsumed_cli_arguments",
)
