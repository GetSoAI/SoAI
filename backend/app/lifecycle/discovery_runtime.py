"""SoAI - Discovery HTTP server blocking runtime helpers [backend/app/lifecycle/discovery_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from threading import Lock

from app.lifecycle.discovery_http_server import DiscoveryHTTPServer

__all__ = (
    "DiscoveryServerThreadState",
    "create_discovery_server_thread_state",
    "serve_discovery_server",
    "shutdown_discovery_server",
)


@dataclass(slots=True)
class DiscoveryServerThreadState:
    lock: Lock
    started: bool = False
    stop_requested: bool = False


def create_discovery_server_thread_state() -> DiscoveryServerThreadState:
    return DiscoveryServerThreadState(lock=Lock())


def serve_discovery_server(
    server: DiscoveryHTTPServer,
    state: DiscoveryServerThreadState,
) -> None:
    with state.lock:
        if state.stop_requested:
            return
        state.started = True
    server.serve_forever()


async def shutdown_discovery_server(
    server: DiscoveryHTTPServer,
    state: DiscoveryServerThreadState,
) -> None:
    with state.lock:
        state.stop_requested = True
        started = state.started
    if started:
        await asyncio.to_thread(server.shutdown)
