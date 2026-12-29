"""SoAI - CLI flag definition and startup action resolution [backend/app/cli/startup_flags.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING, Literal

from core.bootstrap.install_deps_flags import (
    INSTALL_DEPS_BARE_COMMAND,
    INSTALL_DEPS_LONG_OPTION,
    INSTALL_DEPS_SHORT_OPTION,
)
from core.bootstrap.provisioning_arguments import information_cli_action
from core.errors.exceptions import ValidationError
from core.meta.version import __version__

if TYPE_CHECKING:
    type StartupAction = Literal[
        "install_deps",
        "restart",
        "stop",
        "status",
        "password_reset",
        "start",
    ]

__all__ = (
    "apply_environment_flags",
    "build_argument_parser",
    "handle_information_cli_request",
    "normalize_cli_args",
    "requests_background_start",
    "resolve_startup_action",
)


def normalize_cli_args(raw_args: list[str]) -> list[str]:
    normalized: list[str] = []
    expects_value_for: str | None = None

    value_options = {
        "-reset-user-password",
        "--reset-user-password",
        "--provision-initial-user",
    }
    bare_to_option = {
        "background": "--background",
        "reset-user-password": "--reset-user-password",
        "provision-initial-user": "--provision-initial-user",
        "password-stdin": "--password-stdin",
        "help": "--help",
        "version": "--version",
        "start-no-browser": "--start-no-browser",
        "verbose": "--verbose",
        "restart": "--restart",
        "stop": "--stop",
        "status": "--status",
        INSTALL_DEPS_BARE_COMMAND: INSTALL_DEPS_LONG_OPTION,
        "start": "--start",
    }

    terminated = False
    for token in raw_args:
        if terminated:
            normalized.append(token)
            continue
        if token == "--":
            terminated = True
            normalized.append(token)
            continue
        if expects_value_for is not None:
            normalized.append(token)
            expects_value_for = None
            continue

        if token in value_options and "=" not in token:
            normalized.append(token)
            expects_value_for = token
            continue

        if token.startswith("-"):
            normalized.append(token)
            continue

        bare_name, equals, value = token.partition("=")
        option = bare_to_option.get(bare_name)
        if option is None:
            normalized.append(token)
            continue

        if equals:
            normalized.append(f"{option}={value}")
            continue

        normalized.append(option)
        if option in value_options:
            expects_value_for = option

    return normalized


def build_argument_parser(program_name: str | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="SoAI Main Application and Management Utility.",
        prog=program_name,
    )
    parser.add_argument(
        "-version",
        "--version",
        action="version",
        version=f"SoAI {__version__}",
        help="Print the SoAI backend version and exit.",
    )
    parser.add_argument(
        "-reset-user-password",
        "--reset-user-password",
        type=str,
        metavar="USERNAME",
        help="Run the password reset utility for the specified user and exit.",
    )
    parser.add_argument(
        "--provision-initial-user",
        metavar="USERNAME",
        help="Create the initial administrator offline in a stopped SoAI Core installation.",
    )
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the initial password as one bounded UTF-8 value through EOF.",
    )
    parser.add_argument(
        "-background",
        "--background",
        action="store_true",
        help="Start the application as a background process.",
    )
    parser.add_argument(
        "-start-no-browser",
        "--start-no-browser",
        action="store_true",
        help="Prevent automatic browser opening on startup.",
    )
    parser.add_argument(
        "-verbose",
        "--verbose",
        action="store_true",
        help="Enable verbose bootstrap logging output.",
    )
    parser.add_argument(
        "-restart",
        "--restart",
        action="store_true",
        help="Send a restart signal to the running SoAI instance and exit.",
    )
    parser.add_argument(
        "-stop",
        "--stop",
        action="store_true",
        help="Send a stop signal to the running SoAI instance and exit.",
    )
    parser.add_argument(
        "-status",
        "--status",
        action="store_true",
        help="Print the status of the running SoAI instance and exit.",
    )
    parser.add_argument(
        "-start",
        "--start",
        action="store_true",
        help="Start SoAI (same as running without flags, provided for symmetry).",
    )
    parser.add_argument(
        INSTALL_DEPS_SHORT_OPTION,
        INSTALL_DEPS_LONG_OPTION,
        action="store_true",
        help="Provision SoAI runtime dependencies and exit.",
    )
    return parser


def handle_information_cli_request(
    raw_args: list[str],
    *,
    program_name: str | None = None,
) -> int | None:
    action = information_cli_action(raw_args)
    if action == "help":
        build_argument_parser(program_name=program_name).print_help()
        return 0
    if action == "version":
        sys.stdout.write(f"SoAI {__version__}\n")
        return 0
    return None


def apply_environment_flags(args: argparse.Namespace) -> bool:
    if args.start_no_browser:
        os.environ["SOAI_NO_BROWSER"] = "1"
    bootstrap_verbose = os.environ.get("SOAI_BOOTSTRAP_VERBOSE", "") == "1"
    if args.verbose:
        os.environ["SOAI_BOOTSTRAP_VERBOSE"] = "1"
        bootstrap_verbose = True
    return bootstrap_verbose


def resolve_startup_action(parsed_args: argparse.Namespace) -> StartupAction:
    if parsed_args.provision_initial_user is not None or parsed_args.password_stdin:
        raise ValidationError(
            "Offline provisioning requires the installed edition's foreground management launcher."
        )
    if parsed_args.install_deps:
        return "install_deps"
    if parsed_args.restart:
        return "restart"
    if parsed_args.stop:
        return "stop"
    if parsed_args.status:
        return "status"
    if parsed_args.reset_user_password:
        return "password_reset"
    return "start"


def requests_background_start(raw_args: list[str]) -> bool:
    parsed = build_argument_parser().parse_args(normalize_cli_args(raw_args))
    return parsed.background is True and resolve_startup_action(parsed) == "start"
