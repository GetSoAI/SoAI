"""SoAI - Mail transport TLS socket with pinned peer address [backend/features/mail/pinned_tls_socket.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import socket
import ssl

__all__ = ("open_pinned_mail_tls_socket",)


def open_pinned_mail_tls_socket(
    host: str, port: int, timeout: float | None, context: ssl.SSLContext, server_hostname: str
) -> ssl.SSLSocket:
    connection = socket.create_connection((host, port), timeout)
    return context.wrap_socket(connection, server_hostname=server_hostname)
