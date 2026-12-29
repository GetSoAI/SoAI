"""SoAI - Internal protocols for task repository helpers [backend/database/repositories/tasks/internal_protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Protocol

from cryptography.fernet import Fernet

from core.config.protocols import ConfigProtocol
from core.database.protocols import DatabaseCoreProtocol
from core.events.protocols import EventBusProtocol
from core.mutations.storage_composition import MutationStorageComposition
from database.repositories.tasks.durable_acceptance_policy import DurableAcceptancePolicy

__all__ = (
    "DatabaseTasksCoreAndSecretsOwnerProtocol",
    "DatabaseTasksQueueCoreOwnerProtocol",
)


class DatabaseTasksQueueCoreOwnerProtocol(Protocol):
    @property
    def core(self) -> DatabaseCoreProtocol: ...

    @property
    def mutation_storage(self) -> MutationStorageComposition | None: ...


class DatabaseTasksCoreAndSecretsOwnerProtocol(DatabaseTasksQueueCoreOwnerProtocol, Protocol):
    @property
    def config(self) -> ConfigProtocol: ...

    @property
    def event_bus(self) -> EventBusProtocol | None: ...

    @property
    def fernets(self) -> tuple[Fernet, ...]: ...


class DatabaseTaskAdmissionOwnerProtocol(DatabaseTasksQueueCoreOwnerProtocol, Protocol):
    @property
    def durable_acceptance_policy(self) -> DurableAcceptancePolicy: ...

    @property
    def event_bus(self) -> EventBusProtocol | None: ...
