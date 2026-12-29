"""SoAI - Database schema migration runner [backend/database/migrations/runner.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager, nullcontext
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.tasks.type_catalog import TaskTypeCatalog
from database.core.savepoints import SQLiteSavepoint
from database.migrations.registry import DatabaseMigrationStep, build_database_migration_steps
from database.schema_creation import require_initialized_database, sync_create_database_schema
from database.schema_version import (
    CURRENT_DATABASE_SCHEMA_VERSION,
    ensure_supported_database_schema_version,
    read_database_schema_version,
    write_database_schema_version,
)

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = ("upgrade_database_schema_to_current",)


def _index_steps(
    steps: tuple[DatabaseMigrationStep, ...],
) -> dict[int, DatabaseMigrationStep]:
    indexed: dict[int, DatabaseMigrationStep] = {}
    for step in steps:
        if step.from_version in indexed:
            raise StateError(
                f"Duplicate database migration step for from_version: {step.from_version} -> {indexed[step.from_version].to_version} and {step.to_version}.",
            )
        if step.to_version <= step.from_version:
            raise StateError(
                f"Invalid database migration step: from_version={step.from_version} to_version={step.to_version}.",
            )
        indexed[step.from_version] = step
    return indexed


def _resolve_steps(
    from_version: int, task_catalog: TaskTypeCatalog
) -> tuple[DatabaseMigrationStep, ...]:
    indexed = _index_steps(build_database_migration_steps(task_catalog))
    steps: list[DatabaseMigrationStep] = []
    working_version = from_version
    while working_version < CURRENT_DATABASE_SCHEMA_VERSION:
        step = indexed.get(working_version)
        if step is None or step.to_version > CURRENT_DATABASE_SCHEMA_VERSION:
            raise StateError(
                f"Missing database migration step from {working_version} to {CURRENT_DATABASE_SCHEMA_VERSION}."
            )
        steps.append(step)
        working_version = step.to_version
    return tuple(steps)


@contextmanager
def _allow_referenced_table_rebuild(conn: sqlite3.Connection) -> Generator[None]:
    row = conn.execute("PRAGMA foreign_keys").fetchone()
    if row is None:
        raise StateError("Cannot determine foreign-key enforcement for database migration.")
    if row[0] == 0:
        yield
        return
    if conn.in_transaction:
        raise StateError(
            "Database table migration requires a connection without an active transaction."
        )
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        yield
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        restored = conn.execute("PRAGMA foreign_keys").fetchone()
        if restored is None or restored[0] != 1:
            raise StateError("Database migration could not restore foreign-key enforcement.")


def upgrade_database_schema_to_current(
    conn: sqlite3.Connection,
    *,
    logger: LoggerProtocol,
    task_catalog: TaskTypeCatalog,
) -> tuple[int, int]:
    from_version = read_database_schema_version(conn)
    ensure_supported_database_schema_version(from_version)
    if from_version == CURRENT_DATABASE_SCHEMA_VERSION:
        sync_create_database_schema(conn, task_catalog)
        return (from_version, CURRENT_DATABASE_SCHEMA_VERSION)
    require_initialized_database(conn)

    steps = _resolve_steps(from_version, task_catalog)
    rebuilds_referenced_table = any(step.rebuilds_referenced_table for step in steps)
    foreign_key_scope = (
        _allow_referenced_table_rebuild(conn) if rebuilds_referenced_table else nullcontext()
    )
    with foreign_key_scope, SQLiteSavepoint(conn, "upgrade_database_schema"):
        for step in steps:
            logger.warning(
                "Database migration: applying step %s -> %s", step.from_version, step.to_version
            )
            step.apply(conn, logger)
            write_database_schema_version(conn, step.to_version)
        sync_create_database_schema(conn, task_catalog)
        if (
            rebuilds_referenced_table
            and conn.execute("PRAGMA foreign_key_check").fetchone() is not None
        ):
            raise StateError("Database migration would leave invalid foreign-key references.")
    return (from_version, CURRENT_DATABASE_SCHEMA_VERSION)
