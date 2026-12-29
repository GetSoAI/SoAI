"""SoAI - External account server failure classification [backend/features/external_accounts/server_errors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import SoAIError, SoAITimeoutError, ValidationError
from core.errors.external_service_exception import ExternalServiceError
from core.network.errors import is_certificate_verification_failure

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "build_account_authentication_error",
    "build_account_connect_error",
    "build_account_request_error",
    "build_account_session_error",
    "build_account_timeout_error",
)


def build_account_connect_error(
    exception: Exception,
    *,
    message: str,
    service: str,
    host: str,
    port: int,
    operation: str,
) -> SoAIError:
    if isinstance(exception, TimeoutError):
        return build_account_timeout_error(
            exception,
            message=message,
            service=service,
            host=host,
            port=port,
            operation=operation,
        )
    if is_certificate_verification_failure(exception):
        return _publish_server_error(
            ExternalServiceError(message, operation=operation, cause=exception),
            code="external_account_server_certificate_rejected",
            public_message=(
                f"SoAI could not verify the certificate of the {service} server at {host}:{port}. "
                "Check that it is valid for this address, has not expired and is trusted by the "
                "SoAI computer."
            ),
            service=service,
            host=host,
            port=port,
        )
    return _publish_server_error(
        ExternalServiceError(message, operation=operation, cause=exception),
        code="external_account_server_unreachable",
        public_message=(
            f"SoAI could not connect to the {service} server at {host}:{port}. "
            "Check the address, port and security setting."
        ),
        service=service,
        host=host,
        port=port,
    )


def build_account_session_error(
    exception: Exception,
    *,
    service: str,
    host: str,
    port: int,
    operation: str,
) -> SoAIError:
    message = f"The {service} server at {host}:{port} ended the connection or rejected the request."
    if isinstance(exception, TimeoutError):
        return build_account_timeout_error(
            exception,
            message=f"The {service} server at {host}:{port} stopped responding.",
            service=service,
            host=host,
            port=port,
            operation=operation,
        )
    return _publish_server_error(
        ExternalServiceError(message, operation=operation, cause=exception),
        code="external_account_server_interrupted",
        public_message=message,
        service=service,
        host=host,
        port=port,
    )


def build_account_authentication_error(
    message: str,
    *,
    service: str,
    cause: Exception | None = None,
) -> ValidationError:
    error = build_account_request_error(message, cause=cause)
    error.code = "external_account_authentication_failed"
    error.public_details = {"service": service}
    return error


def build_account_request_error(
    message: str,
    *,
    cause: Exception | None = None,
) -> ValidationError:
    error = ValidationError(message, cause=cause)
    error.public_message = message
    return error


def build_account_timeout_error(
    exception: Exception,
    *,
    message: str,
    service: str,
    host: str,
    port: int,
    operation: str,
) -> SoAIError:
    return _publish_server_error(
        SoAITimeoutError(message, operation=operation, cause=exception),
        code="external_account_server_timeout",
        public_message=(
            f"The {service} server at {host}:{port} did not answer in time. "
            "Check the address, port and security setting."
        ),
        service=service,
        host=host,
        port=port,
    )


def _publish_server_error(
    error: SoAIError,
    *,
    code: str,
    public_message: str,
    service: str,
    host: str,
    port: int,
) -> SoAIError:
    details: JSONDict = {"service": service, "host": host, "port": port}
    error.code = code
    error.details = dict(details)
    error.public_message = public_message
    error.public_details = details
    return error
