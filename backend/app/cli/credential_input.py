"""SoAI - Hidden credential confirmation and offline password framing [backend/app/cli/credential_input.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import getpass
import warnings

from core.errors.exceptions import ValidationError
from core.system.stdin_input import read_stdin_bytes_through_eof
from core.timing.constants import EXTENDED_TIMEOUT_SEC
from core.validation.password_strength import PasswordStrengthEvaluator, validate_password_bounds


def _read_hidden_password(prompt: str) -> str:
    password = getpass.getpass(prompt)
    try:
        return password.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le")
    except UnicodeError as exception:
        raise ValidationError(
            "Password input must contain valid Unicode text. Retry from an interactive terminal."
        ) from exception


def read_confirmed_password() -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            password = _read_hidden_password("Enter new password: ")
            confirmation = _read_hidden_password("Confirm new password: ")
        except getpass.GetPassWarning as exception:
            raise ValidationError(
                "Hidden password input is unavailable. Retry from an interactive terminal."
            ) from exception
    if password != confirmation:
        raise ValidationError("Passwords do not match. Retry the command.")
    return password


def decode_initial_password_stdin(content: bytes) -> str:
    try:
        password = content.decode("utf-8", errors="strict")
    except UnicodeError as exception:
        raise ValidationError(
            "Password input must be valid UTF-8 without a byte-order mark."
        ) from exception
    if password.startswith("\ufeff"):
        raise ValidationError("Password input must not contain a byte-order mark.")
    if password.endswith("\r\n"):
        password = password[:-2]
    elif password.endswith(("\r", "\n")):
        password = password[:-1]
    if "\r" in password or "\n" in password:
        raise ValidationError("Password input must contain exactly one value followed by EOF.")
    validate_password_bounds(password)
    return password


def read_initial_password(*, password_stdin: bool) -> str:
    if password_stdin:
        content = read_stdin_bytes_through_eof(
            maximum_bytes=4 * PasswordStrengthEvaluator.MAX_LENGTH + 2,
            timeout_seconds=EXTENDED_TIMEOUT_SEC,
        )
        return decode_initial_password_stdin(content)
    password = read_confirmed_password()
    validate_password_bounds(password)
    return password


__all__ = (
    "decode_initial_password_stdin",
    "read_confirmed_password",
    "read_initial_password",
)
