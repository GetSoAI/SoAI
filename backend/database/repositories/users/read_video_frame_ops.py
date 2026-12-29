"""SoAI - Database read_video frame artifact write transactions [backend/database/repositories/users/read_video_frame_ops.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.read_video.operations import (
    ReadVideoFrameCompletion,
    ReadVideoFrameReservation,
)
from database.core.query_execution import sync_fetch_changes_count
from database.repositories.users.read_video_lease_ops import read_video_lease_is_current

__all__ = (
    "sync_complete_frame",
    "sync_fail_frame",
    "sync_reserve_frames",
)


def sync_reserve_frames(
    conn: sqlite3.Connection,
    job_id: str,
    lease_token: str,
    frames: tuple[ReadVideoFrameReservation, ...],
) -> bool:
    if not read_video_lease_is_current(conn, job_id, lease_token):
        return False
    if not frames:
        return True
    conn.executemany(
        """
        INSERT INTO read_video_frames (job_id, frame_index, timestamp_seconds, status)
        VALUES (?, ?, ?, 'pending')
        ON CONFLICT(job_id, frame_index) DO NOTHING
        """,
        [(job_id, frame.frame_index, frame.timestamp_seconds) for frame in frames],
    )
    return True


def sync_complete_frame(
    conn: sqlite3.Connection, completion: ReadVideoFrameCompletion, lease_token: str
) -> bool:
    if not read_video_lease_is_current(conn, completion.job_id, lease_token):
        return False
    conn.execute(
        """
        UPDATE read_video_frames
        SET status = 'completed', artifact_path = ?, content_type = ?, byte_size = ?,
            encoded_chars = ?, width = ?, height = ?, source_width = ?, source_height = ?,
            error_message = NULL
        WHERE job_id = ? AND frame_index = ? AND status != 'completed'
        """,
        (
            completion.artifact_path,
            completion.content_type,
            completion.byte_size,
            completion.encoded_chars,
            completion.width,
            completion.height,
            completion.source_width,
            completion.source_height,
            completion.job_id,
            completion.frame_index,
        ),
    )
    return sync_fetch_changes_count(conn) > 0


def sync_fail_frame(
    conn: sqlite3.Connection,
    job_id: str,
    lease_token: str,
    frame_index: int,
    error_message: str,
) -> bool:
    if not read_video_lease_is_current(conn, job_id, lease_token):
        return False
    conn.execute(
        """
        UPDATE read_video_frames
        SET status = 'failed', error_message = ?
        WHERE job_id = ? AND frame_index = ? AND status != 'completed'
        """,
        (error_message, job_id, frame_index),
    )
    return sync_fetch_changes_count(conn) > 0
