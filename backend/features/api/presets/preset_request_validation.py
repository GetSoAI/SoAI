"""SoAI - Strict preset HTTP input validation [backend/features/api/presets/preset_request_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

import pydantic

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.meta.soai_v1 import SoAIV1StrictModel
from core.presets.identity import require_preset_id
from core.types.json import JSONDict
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from features.api.runtime.errors import raise_invalid_request, raise_payload_too_large
from features.api.runtime.request_payloads import read_bounded_json_dict_payload_or_raise

if TYPE_CHECKING:
    from fastapi import Request

    from core.presets.catalog import PresetCatalog

__all__ = (
    "map_preset_validation_error",
    "read_preset_payload",
    "require_addressed_delete_query",
    "require_preset_path_id",
    "require_reset_query",
)

_BODY_BYTES_PER_SECTIONS_BYTE = 2
_BYTES_PER_KIB = 1024


async def read_preset_payload[ModelType: SoAIV1StrictModel](
    request: Request,
    model_type: type[ModelType],
    catalog: PresetCatalog,
) -> tuple[ModelType, JSONDict]:
    max_body_bytes = catalog.max_sections_json_bytes * _BODY_BYTES_PER_SECTIONS_BYTE
    payload = await read_bounded_json_dict_payload_or_raise(
        request,
        max_body_bytes=max_body_bytes,
        invalid_json_message=f"Invalid {catalog.label} JSON payload.",
        invalid_object_message=f"{catalog.capitalized_label} payload must be an object.",
        payload_too_large_message=(
            f"{catalog.capitalized_label} payload exceeds the "
            f"{max_body_bytes // _BYTES_PER_KIB} KiB limit."
        ),
        normalization_error_message=f"Invalid {catalog.label} payload.",
        strict_utf8=True,
        reject_duplicate_keys=True,
    )
    try:
        return model_type.model_validate(payload), payload
    except pydantic.ValidationError:
        raise_invalid_request(request, f"Invalid {catalog.label} payload.")


def require_preset_path_id(request: Request, preset_id: str, catalog: PresetCatalog) -> str:
    try:
        return require_preset_id(preset_id)
    except ValidationError:
        raise_invalid_request(request, f"Invalid {catalog.label} identifier.")


def _require_exact_query(
    request: Request,
    catalog: PresetCatalog,
    *,
    expected_name: str,
) -> str:
    query_items = list(request.query_params.multi_items())
    if len(query_items) != 1 or query_items[0][0] != expected_name:
        raise_invalid_request(request, f"Invalid {catalog.label} query parameters.")
    return query_items[0][1]


def require_addressed_delete_query(request: Request, catalog: PresetCatalog) -> int:
    raw_revision = _require_exact_query(request, catalog, expected_name="expected_revision")
    if not raw_revision or raw_revision[0] == "0" or not raw_revision.isascii():
        raise_invalid_request(request, "Invalid expected_revision query value.")
    if not all("0" <= character <= "9" for character in raw_revision):
        raise_invalid_request(request, "Invalid expected_revision query value.")
    maximum_revision = str(JAVASCRIPT_SAFE_INTEGER_MAX)
    if len(raw_revision) > len(maximum_revision) or (
        len(raw_revision) == len(maximum_revision) and raw_revision > maximum_revision
    ):
        raise_invalid_request(request, "Invalid expected_revision query value.")
    revision = int(raw_revision)
    return revision


def require_reset_query(request: Request, catalog: PresetCatalog) -> None:
    if _require_exact_query(request, catalog, expected_name="confirm") != "true":
        raise_invalid_request(request, "Reset confirmation must be exactly true.")


def map_preset_validation_error(
    request: Request, exception: Exception, catalog: PresetCatalog
) -> None:
    if isinstance(exception, PayloadTooLargeError):
        raise_payload_too_large(request, catalog.sections_limit_message)
    if isinstance(exception, ValidationError):
        raise_invalid_request(request, f"Invalid {catalog.label} settings.")
    raise exception
