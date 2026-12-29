"""SoAI - Durable mutation admission wall-clock watermark [backend/database/repositories/tasks/mutation_admission_clock.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

__all__ = ("advance_mutation_admission_clock",)


def advance_mutation_admission_clock(connection: sqlite3.Connection, server_time_ms: int) -> int:
    connection.execute(
        """INSERT INTO mutation_admission_clock (singleton, server_time_watermark_ms)
        VALUES (1, ?) ON CONFLICT(singleton) DO UPDATE SET
        server_time_watermark_ms = MAX(server_time_watermark_ms, excluded.server_time_watermark_ms)""",
        (server_time_ms,),
    )
    return int(
        connection.execute(
            "SELECT server_time_watermark_ms FROM mutation_admission_clock WHERE singleton = 1"
        ).fetchone()[0]
    )
