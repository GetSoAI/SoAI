"""SoAI - Model discovery commit outcomes [backend/core/database/model_discovery_mutations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

__all__ = ("ModelDiscoveryCommitOptions", "ModelDiscoveryCommitOutcome")


class ModelDiscoveryCommitOptions(TypedDict, total=False):
    discovery_task_id: str
    invalid_universal_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ModelDiscoveryCommitOutcome:
    committed_universal_ids: tuple[str, ...]
    removed_universal_ids: tuple[str, ...]
    superseded_provider_ids: tuple[str, ...]
    added_universal_ids: tuple[str, ...] = ()
    deactivated_universal_ids: tuple[str, ...] = ()
    cancelled: bool = False
