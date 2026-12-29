"""SoAI - Typed network policy and download errors [backend/core/network/errors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ssl

from core.errors.exceptions import ValidationError
from core.errors.external_service_exception import ExternalServiceError

__all__ = (
    "DownloadChecksumError",
    "HTTPDownloadInsecureSchemeError",
    "HTTPDownloadSizeLimitError",
    "HTTPDownloadRedirectError",
    "HTTPDownloadTooManyRedirectsError",
    "HTTPReadUnavailableError",
    "NetworkPolicyDeniedError",
    "NetworkPolicyError",
    "NetworkPolicyResolutionError",
    "is_certificate_verification_failure",
)


class NetworkPolicyError(ValidationError): ...


class NetworkPolicyDeniedError(NetworkPolicyError): ...


class NetworkPolicyResolutionError(NetworkPolicyError): ...


class HTTPDownloadInsecureSchemeError(ValidationError): ...


class HTTPDownloadSizeLimitError(ValidationError): ...


class DownloadChecksumError(ValidationError):
    code: str | int = "download_checksum_mismatch"
    public_message: str | None = "The downloaded file is damaged or incomplete. Retry the download."


class HTTPDownloadRedirectError(ValidationError): ...


class HTTPDownloadTooManyRedirectsError(HTTPDownloadRedirectError): ...


class HTTPReadUnavailableError(ExternalServiceError):
    code: str | int = "download_source_unreachable"
    public_message: str | None = (
        "The download server cannot be reached. Check the network, then retry."
    )


def is_certificate_verification_failure(exception: BaseException) -> bool:
    pending = [exception]
    visited: set[int] = set()
    while pending:
        cause = pending.pop()
        if id(cause) in visited:
            continue
        visited.add(id(cause))
        if isinstance(cause, ssl.SSLCertVerificationError):
            return True
        if cause.__cause__ is not None:
            pending.append(cause.__cause__)
        if cause.__context__ is not None:
            pending.append(cause.__context__)
    return False
