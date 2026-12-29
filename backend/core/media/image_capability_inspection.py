"""SoAI - Model-owned image discovery evidence [backend/core/media/image_capability_inspection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.media.built_in_image_identity import is_built_in_image_universal_id
from core.models.capability_inspection import (
    build_model_capability_inspection,
    model_capability_inspection_fingerprint,
    project_model_capability_inspection,
)
from core.models.provider_backing import is_provider_backed_model
from core.types.json import JSONDict, JSONValue

__all__ = (
    "build_local_image_capability_inspection",
    "resolve_local_image_setup_issue",
    "ImageDiscoveryVariantEvidence",
    "read_image_discovery_variant_evidence",
)


def build_local_image_capability_inspection(
    metadata: JSONDict,
    *,
    declaration: JSONValue,
    descriptor: JSONValue,
    backend_variant: str | None,
    upstream_model_name: str,
    failure_code: Literal["metadata_invalid", "runtime_unavailable"] | None = None,
) -> JSONDict:
    return {
        **build_model_capability_inspection(
            metadata,
            input_fingerprint=model_capability_inspection_fingerprint(
                {"declaration": declaration, "descriptor": descriptor, "variant": backend_variant}
            ),
            upstream_model_name=upstream_model_name,
            failure_code=failure_code,
        ),
        "local_image_execution": declaration,
        "image_descriptor": descriptor,
    }


def resolve_local_image_setup_issue(info: JSONDict) -> str | None:
    if (
        info.get("local_image_execution") is not None
        or "local_image_execution" not in info
        or is_provider_backed_model(info)
    ):
        return None
    inspection = project_model_capability_inspection(info.get("capability_inspection"))
    if inspection is None or inspection.get("outcome") != "degraded":
        return None
    if inspection.get("failure_code") == "runtime_unavailable":
        quantization_issue = info.get("image_quantization_issue")
        if quantization_issue in ("image_quantization_dependency", "image_quantization_gpu"):
            return quantization_issue
        return "image_backend_unavailable"
    if inspection.get("failure_code") == "metadata_invalid":
        return "image_contract_invalid"
    return None


@dataclass(frozen=True, slots=True)
class ImageDiscoveryVariantEvidence:
    fingerprint: str | None
    declaration: JSONValue
    descriptor: JSONValue

    def supports(self, installed_variant: str) -> bool:
        return self.fingerprint == model_capability_inspection_fingerprint(
            {
                "declaration": self.declaration,
                "descriptor": self.descriptor,
                "variant": installed_variant,
            }
        )


def read_image_discovery_variant_evidence(info: JSONDict) -> ImageDiscoveryVariantEvidence | None:
    if "local_image_execution" not in info or is_provider_backed_model(info):
        return None
    universal_id = info.get("universal_id")
    if isinstance(universal_id, str) and is_built_in_image_universal_id(universal_id):
        return None
    inspection = info.get("capability_inspection")
    fingerprint = (
        inspection.get("input_fingerprint")
        if isinstance(inspection, dict) and inspection.get("outcome") == "success"
        else None
    )
    return ImageDiscoveryVariantEvidence(
        fingerprint if isinstance(fingerprint, str) else None,
        info.get("local_image_execution"),
        info.get("image_descriptor"),
    )
