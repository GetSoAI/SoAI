"""SoAI - Provider-guarded model discovery snapshots [backend/core/models/discovery_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.models.artifact_observation import (
    compact_model_artifact_record,
    model_discovery_artifact_id,
)
from core.models.capability_inspection import model_capability_inspection_fingerprint
from core.models.provider_backing import is_provider_backed_model
from core.platform.os import is_windows
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue, is_json_dict

__all__ = ("ModelDiscoverySnapshot", "encode_model_discovery_result")


@dataclass(frozen=True, slots=True)
class ModelDiscoverySnapshot:
    models: dict[str, JSONDict]
    provider_configuration_fingerprints: dict[str, str]
    provider_catalog_only: bool = False
    inventory_complete: bool = True
    retained_model_ids: tuple[str, ...] = ()
    scanned_roots: tuple[str, ...] = ()
    invalid_universal_ids: tuple[str, ...] = ()
    storage_root_fingerprints: dict[str, str] | None = None
    configured_storage_roots: tuple[str, ...] | None = None

    @classmethod
    def for_local_storage(
        cls, models: dict[str, JSONDict], path: str, before: FileIdentity | None
    ) -> ModelDiscoverySnapshot:
        fingerprint = cls.scanned_storage_fingerprint(path, before) if before is not None else None
        return cls(
            models if fingerprint is not None else {},
            {},
            inventory_complete=fingerprint is not None,
            storage_root_fingerprints={path: fingerprint} if fingerprint is not None else {},
        )

    @staticmethod
    def scanned_storage_fingerprint(path: str, before: FileIdentity | None = None) -> str | None:
        try:
            current = FileIdentity.from_stat(os.stat(path))
        except OSError:
            return None
        if (
            not current.is_directory
            or not current.inode
            or before is not None
            and not before.matches_file_object(current)
        ):
            return None
        return model_capability_inspection_fingerprint(
            {
                "root": model_discovery_artifact_id(path),
                "device": current.device,
                "inode": current.inode,
                "birth": current.identity_timestamp_ns if is_windows() else None,
            }
        )

    @property
    def is_partial_local_inventory(self) -> bool:
        return (
            not self.inventory_complete
            and not self.scanned_roots
            and not self.provider_catalog_only
            and not self.provider_configuration_fingerprints
            and all(record.get("provider_id") is None for record in self.models.values())
        )

    @property
    def is_partial_provider_inventory(self) -> bool:
        return (
            not self.inventory_complete
            and not self.scanned_roots
            and bool(self.provider_configuration_fingerprints)
            and all(is_provider_backed_model(record) for record in self.models.values())
        )

    def to_dict(self) -> JSONDict:
        payload: JSONDict = {
            "type": "guarded_model_discovery",
            "models": self.models,
            "provider_configuration_fingerprints": self.provider_configuration_fingerprints,
            "provider_catalog_only": self.provider_catalog_only,
        }
        if not self.inventory_complete:
            payload["inventory_complete"] = False
        if self.retained_model_ids:
            payload["retained_model_ids"] = list(self.retained_model_ids)
        if self.scanned_roots:
            payload["scanned_roots"] = list(self.scanned_roots)
        if self.storage_root_fingerprints is not None:
            payload["storage_root_fingerprints"] = dict(self.storage_root_fingerprints)
        return payload

    @classmethod
    def from_dict(cls, value: JSONDict) -> ModelDiscoverySnapshot:
        models_value = value.get("models")
        fingerprints_value = value.get("provider_configuration_fingerprints")
        provider_catalog_only = value.get("provider_catalog_only", False)
        inventory_complete = value.get("inventory_complete", True)
        retained_model_ids = value.get("retained_model_ids", [])
        scanned_roots = value.get("scanned_roots", [])
        storage_roots = value.get("storage_root_fingerprints")
        if (
            not is_json_dict(models_value)
            or not is_json_dict(fingerprints_value)
            or not isinstance(provider_catalog_only, bool)
            or not isinstance(inventory_complete, bool)
        ):
            raise ValidationError("Guarded model discovery snapshot is malformed.")
        if not isinstance(retained_model_ids, list) or any(
            not isinstance(model_id, str) or not model_id for model_id in retained_model_ids
        ):
            raise ValidationError("Retained model discovery identities are malformed.")
        if not isinstance(scanned_roots, list) or any(
            not isinstance(path, str) or not os.path.isabs(path) for path in scanned_roots
        ):
            raise ValidationError("Scanned model roots are malformed.")
        models: dict[str, JSONDict] = {}
        for model_id, model in models_value.items():
            if not is_json_dict(model):
                raise ValidationError("Guarded model discovery contains malformed model data.")
            models[model_id] = model
        fingerprints: dict[str, str] = {}
        for provider_id, fingerprint in fingerprints_value.items():
            if (
                not provider_id
                or not isinstance(fingerprint, str)
                or not is_canonical_sha256_hexdigest(fingerprint)
            ):
                raise ValidationError(
                    "Guarded model discovery contains an invalid configuration identity."
                )
            fingerprints[provider_id] = fingerprint
        for model in models.values():
            model_provider_id: JSONValue = model.get("provider_id")
            if model_provider_id is not None and (
                not isinstance(model_provider_id, str) or model_provider_id not in fingerprints
            ):
                raise ValidationError("Guarded model discovery omitted a model's provider scope.")
        retained = tuple(model_id for model_id in retained_model_ids if isinstance(model_id, str))
        storage_fingerprints: dict[str, str] | None = None
        if "storage_root_fingerprints" in value:
            if not is_json_dict(storage_roots):
                raise ValidationError("Model storage roots are malformed.")
            storage_fingerprints = {}
            for path, fingerprint in storage_roots.items():
                if (
                    not os.path.isabs(path)
                    or not isinstance(fingerprint, str)
                    or not is_canonical_sha256_hexdigest(fingerprint)
                ):
                    raise ValidationError("Model storage identity is invalid.")
                storage_fingerprints[path] = fingerprint
        return cls(
            models,
            fingerprints,
            provider_catalog_only,
            inventory_complete,
            retained,
            tuple(path for path in scanned_roots if isinstance(path, str)),
            storage_root_fingerprints=storage_fingerprints,
        )


def encode_model_discovery_result(
    result: ModelDiscoverySnapshot | dict[str, JSONDict] | None,
) -> JSONDict | None:
    if result is None:
        return None
    models = result.models if isinstance(result, ModelDiscoverySnapshot) else result
    compact: JSONDict = {
        identifier: compact_model_artifact_record(record) for identifier, record in models.items()
    }
    return (
        {**result.to_dict(), "models": compact}
        if isinstance(result, ModelDiscoverySnapshot)
        else compact
    )
