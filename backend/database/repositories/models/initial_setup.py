"""SoAI - Commit initial model setup and notify signed-in clients [backend/database/repositories/models/initial_setup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.events.domain_event_payload import build_domain_event_payload
from core.events.types_models_model_events import InitialModelSetupCompletedEvent
from core.models.initial_setup import INITIAL_MODEL_SETUP_PENDING
from core.timing.epoch import epoch_ms
from database.repositories.event_outbox.sync_ops import sync_enqueue_domain_event_payload

__all__ = ("sync_complete_initial_model_setup",)


def sync_complete_initial_model_setup(connection: sqlite3.Connection) -> None:
    removed = connection.execute(
        "DELETE FROM webui_system_settings WHERE key = ?", (INITIAL_MODEL_SETUP_PENDING,)
    )
    if removed.rowcount == 1:
        created_at_ms = epoch_ms()
        sync_enqueue_domain_event_payload(
            connection,
            event_type=InitialModelSetupCompletedEvent.__name__,
            payload=build_domain_event_payload(fields={}, timestamp_unix=created_at_ms / 1000),
            created_at_ms=created_at_ms,
        )
