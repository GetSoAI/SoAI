"""SoAI - Database migration step registry [backend/database/migrations/registry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.tasks.type_catalog import TaskTypeCatalog, build_base_task_catalog
from database.migrations.schema_1_to_2 import migrate_database_schema_1_to_2
from database.migrations.schema_2_to_3 import migrate_database_schema_2_to_3
from database.migrations.schema_3_to_4 import migrate_database_schema_3_to_4
from database.migrations.schema_4_to_5 import migrate_database_schema_4_to_5

if TYPE_CHECKING:
    import sqlite3

    from core.logging.protocols import LoggerProtocol

__all__ = (
    "DatabaseMigrationStep",
    "build_database_migration_steps",
)


@dataclass(frozen=True, slots=True)
class DatabaseMigrationStep:
    from_version: int
    to_version: int
    apply: Callable[[sqlite3.Connection, LoggerProtocol], None]
    rebuilds_referenced_table: bool = False


def build_database_migration_steps(
    task_catalog: TaskTypeCatalog | None = None,
) -> tuple[DatabaseMigrationStep, ...]:
    return (
        DatabaseMigrationStep(
            from_version=1,
            to_version=2,
            apply=migrate_database_schema_1_to_2,
        ),
        DatabaseMigrationStep(
            from_version=2,
            to_version=3,
            apply=migrate_database_schema_2_to_3,
        ),
        DatabaseMigrationStep(
            from_version=3,
            to_version=4,
            apply=migrate_database_schema_3_to_4,
        ),
        DatabaseMigrationStep(
            from_version=4,
            to_version=5,
            apply=partial(
                migrate_database_schema_4_to_5,
                task_catalog=(
                    task_catalog if task_catalog is not None else build_base_task_catalog()
                ),
            ),
            rebuilds_referenced_table=True,
        ),
    )
