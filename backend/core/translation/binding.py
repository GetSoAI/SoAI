"""SoAI - Immutable translation model and parameter identity [backend/core/translation/binding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError
from core.models.model_context import ModelContext
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.translation.manifest import TranslationBinding, translation_fingerprint
from core.types.json import JSONDict

__all__ = ("build_translation_binding",)


def build_translation_binding(context: ModelContext, model: JSONDict) -> TranslationBinding:
    provider = (context.provider_details or {}).get("provider_id")
    artifact_revision = model.get("artifact_revision")
    identity: JSONDict = {
        "path": context.model_path,
        "model_format": model.get("model_format"),
        "source_model_id": context.source_model_id,
        "artifact_revision": artifact_revision,
        "artifact_hash": model.get("sha256"),
        "content_hash": model.get("content_hash"),
        "file_modified_at_ms": model.get("file_modified_at_ms"),
        "resolved_revision": model.get("resolved_revision"),
        "provider_revision": model.get("provider_revision"),
    }
    if model.get("artifact_observation") is not None and not (
        isinstance(artifact_revision, str) and is_canonical_sha256_hexdigest(artifact_revision)
    ):
        inspection = model.get("capability_inspection")
        fingerprint = (
            inspection.get("artifact_fingerprint") if isinstance(inspection, dict) else None
        )
        if not isinstance(fingerprint, str) or not is_canonical_sha256_hexdigest(fingerprint):
            raise StateError(
                "The translation model inference identity is unavailable. Rediscover the model."
            )
        identity["artifact_revision"] = fingerprint
    if isinstance(provider, str):
        configuration = model.get("provider_configuration_fingerprint")
        if not isinstance(configuration, str) or not is_canonical_sha256_hexdigest(configuration):
            raise StateError("The translation provider configuration identity is unavailable.")
        del identity["provider_revision"]
        identity["provider_configuration_fingerprint"] = configuration
    return TranslationBinding(
        context.universal_id,
        context.source_model_id,
        context.plugin,
        provider if isinstance(provider, str) else None,
        translation_fingerprint(identity),
        translation_fingerprint(context.parameters),
    )
