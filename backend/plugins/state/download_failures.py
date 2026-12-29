"""SoAI - Plugin download public failure guidance [backend/plugins/state/download_failures.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import httpx2

from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error_code
from core.network.errors import NetworkPolicyResolutionError

__all__ = ("classify_plugin_http_failure", "project_plugin_download_failure")

_MESSAGES: tuple[tuple[str, str], ...] = (
    (
        "plugin_download_dns_failed",
        "The download hostname could not be resolved. Check the URL and DNS settings.",
    ),
    (
        "plugin_download_transfer_failed",
        "The package transfer was invalid or incomplete. Check the server and retry.",
    ),
    ("plugin_download_invalid_url", "Enter a complete HTTP or HTTPS plugin URL."),
    (
        "plugin_download_invalid_filename",
        "Use a URL ending in a valid .soaiplugin package filename.",
    ),
    (
        "plugin_download_insecure_url",
        "Plugin downloads require HTTPS. Use a secure URL or review administrator settings.",
    ),
    ("plugin_download_downloads_disabled", "Plugin downloads are disabled by the administrator."),
    (
        "plugin_download_invalid_plugin",
        "The downloaded content is not a valid plugin package. Download a valid package from a trusted source.",
    ),
    (
        "plugin_download_conflict",
        "A plugin package already exists at the destination. Check Plugins before retrying.",
    ),
    (
        "plugin_download_rejected",
        "The plugin package was rejected by package policy. Use a valid package from a trusted source.",
    ),
    (
        "plugin_download_too_many_redirects",
        "The download exceeded the redirect limit. Use a direct HTTPS package URL.",
    ),
    (
        "plugin_download_redirect_error",
        "The download redirect failed. Use a direct HTTPS package URL.",
    ),
    (
        "plugin_download_connection_failed",
        "The download server cannot be reached. Check the URL and network, then retry.",
    ),
    (
        "plugin_download_timeout",
        "The plugin download timed out. Check the server and network, then retry.",
    ),
    (
        "plugin_download_http_failed",
        "The download server rejected the request. Check the package URL and access, then retry.",
    ),
    ("offline_mode", "Plugin downloads are unavailable while offline mode is active."),
    (
        "plugin_download_network_policy_violation",
        "The download destination is blocked by network policy. Review the destination and administrator settings.",
    ),
    ("insufficient_disk_space", "Not enough storage headroom. Free space or wait, then retry."),
    (
        "file_access_denied",
        "Access to download files was denied. Check storage permissions, then retry.",
    ),
    ("file_in_use", "Another program is using the download files. Close it or wait, then retry."),
    (
        "file_operation_failed",
        "The file operation could not finish. Check storage and server diagnostics before retrying.",
    ),
)


def classify_plugin_http_failure(
    exception: (
        httpx2.HTTPStatusError | httpx2.RequestError | NetworkPolicyResolutionError | TimeoutError
    ),
) -> tuple[str, int]:
    if isinstance(exception, httpx2.HTTPStatusError):
        return "plugin_download_http_failed", exception.response.status_code
    if isinstance(exception, NetworkPolicyResolutionError):
        return "plugin_download_dns_failed", 503
    if isinstance(exception, httpx2.TimeoutException | TimeoutError):
        return "plugin_download_timeout", 503
    return "plugin_download_connection_failed", 503


def project_plugin_download_failure(code: str, *, trace_id: str | None) -> ErrorPublicPayload:
    return project_public_error_code(
        code=code,
        message=next(
            (message for failure_code, message in _MESSAGES if failure_code == code),
            "The plugin download could not finish. Check Tasks, Plugins and server diagnostics before retrying.",
        ),
        trace_id=trace_id,
    )
