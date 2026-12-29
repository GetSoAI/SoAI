"""SoAI - Scope-neutral authenticated preset library routes [backend/features/api/presets/preset_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from core.errors.exceptions import PayloadTooLargeError, StateError, ValidationError
from core.types.json import JSONDict
from features.api.presets.preset_request_validation import (
    map_preset_validation_error,
    read_preset_payload,
    require_addressed_delete_query,
    require_preset_path_id,
    require_reset_query,
)
from features.api.runtime.audit import log_audit_event
from features.api.runtime.context import ApiContext, get_request_trace_id, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import raise_conflict, raise_not_found
from features.api.runtime.responses import create_no_content_response
from features.api.schemas.presets import (
    PresetCreateRequest,
    PresetRenameRequest,
    PresetReplaceRequest,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fastapi import APIRouter, params

    from core.presets.catalog import PresetCatalog
    from core.presets.contracts import PresetMutationResult, PresetProjectedRecord
    from core.presets.protocols import PresetRepositoryProtocol

__all__ = ("register_preset_library_routes",)


def _require_sections(raw_payload: JSONDict, catalog: PresetCatalog) -> JSONDict:
    sections = raw_payload.get("sections")
    if not isinstance(sections, dict):
        raise ValidationError(f"{catalog.capitalized_label} sections must be an object.")
    return sections


def _require_mutation_success(
    request: Request, result: PresetMutationResult, catalog: PresetCatalog
) -> None:
    status = result["status"]
    if status == "success":
        return
    label = catalog.label
    if status == "not_found":
        raise_not_found(request, f"{catalog.capitalized_label} not found.")
    error_messages = {
        "name_conflict": f"A {label} with this name already exists.",
        "revision_conflict": f"The {label} changed before this operation completed.",
        "revision_exhausted": f"The {label} revision cannot be advanced.",
        "limit_reached": f"The {label} library limit has been reached.",
        "corrupt_record": f"The {label} record is corrupt. Reset the preset library.",
    }
    raise_conflict(request, error_messages[status], error_type=catalog.error_codes[status])


def _return_mutation(
    request: Request, result: PresetMutationResult, catalog: PresetCatalog
) -> PresetProjectedRecord:
    _require_mutation_success(request, result, catalog)
    preset = result["preset"]
    if preset is None:
        raise StateError(f"Successful {catalog.label} record mutation has no record.")
    return preset


def _raise_validation(request: Request, exception: Exception, catalog: PresetCatalog) -> NoReturn:
    map_preset_validation_error(request, exception, catalog)
    raise StateError(f"{catalog.capitalized_label} validation mapping returned unexpectedly.")


def register_preset_library_routes(
    router: APIRouter,
    *,
    path: str,
    catalog: PresetCatalog,
    resolve_repository: Callable[[ApiContext], PresetRepositoryProtocol],
    dependencies: Sequence[params.Depends],
    audit_prefix: str,
) -> None:
    scope = catalog.scope
    library_target = f"{scope}_preset_library"
    item_path = f"{path}/{{preset_id}}"

    @router.get(path, name=f"list_{scope}_presets", dependencies=dependencies)
    async def list_presets(
        request: Request,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        result = await resolve_repository(api_context).list_presets(current_user["id"])
        diagnostics = (
            api_context.dependencies.chat_preset_integrity_diagnostics
            if scope == "chat"
            else api_context.dependencies.studio_preset_integrity_diagnostics
        )
        diagnostics.log(
            user_id=current_user["id"],
            invalid_count=result["structurally_invalid_count"],
            trace_id=get_request_trace_id(request),
        )
        return JSONResponse(content=result)

    @router.post(path, name=f"create_{scope}_preset", status_code=201, dependencies=dependencies)
    async def create_preset(
        request: Request,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        payload, raw_payload = await read_preset_payload(request, PresetCreateRequest, catalog)
        try:
            result = await resolve_repository(api_context).create_preset(
                user_id=current_user["id"],
                name=payload.name,
                sections=_require_sections(raw_payload, catalog),
            )
        except (PayloadTooLargeError, ValidationError) as exception:
            _raise_validation(request, exception, catalog)
        preset = _return_mutation(request, result, catalog)
        log_audit_event(request, f"CREATE_{audit_prefix}", library_target)
        return JSONResponse(content=preset, status_code=201)

    @router.patch(item_path, name=f"rename_{scope}_preset", dependencies=dependencies)
    async def rename_preset(
        request: Request,
        preset_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        resolved_id = require_preset_path_id(request, preset_id, catalog)
        payload, _raw_payload = await read_preset_payload(request, PresetRenameRequest, catalog)
        try:
            result = await resolve_repository(api_context).rename_preset(
                user_id=current_user["id"],
                preset_id=resolved_id,
                expected_revision=payload.expected_revision,
                name=payload.name,
            )
        except ValidationError as exception:
            _raise_validation(request, exception, catalog)
        preset = _return_mutation(request, result, catalog)
        log_audit_event(request, f"RENAME_{audit_prefix}", resolved_id)
        return JSONResponse(content=preset)

    @router.put(item_path, name=f"replace_{scope}_preset", dependencies=dependencies)
    async def replace_preset(
        request: Request,
        preset_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        resolved_id = require_preset_path_id(request, preset_id, catalog)
        payload, raw_payload = await read_preset_payload(request, PresetReplaceRequest, catalog)
        try:
            result = await resolve_repository(api_context).replace_preset(
                user_id=current_user["id"],
                preset_id=resolved_id,
                expected_revision=payload.expected_revision,
                name=payload.name,
                sections=_require_sections(raw_payload, catalog),
            )
        except (PayloadTooLargeError, ValidationError) as exception:
            _raise_validation(request, exception, catalog)
        preset = _return_mutation(request, result, catalog)
        log_audit_event(request, f"REPLACE_{audit_prefix}", resolved_id)
        return JSONResponse(content=preset)

    @router.delete(
        item_path, name=f"delete_{scope}_preset", status_code=204, dependencies=dependencies
    )
    async def delete_preset(
        request: Request,
        preset_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> Response:
        resolved_id = require_preset_path_id(request, preset_id, catalog)
        expected_revision = require_addressed_delete_query(request, catalog)
        result = await resolve_repository(api_context).delete_preset(
            user_id=current_user["id"],
            preset_id=resolved_id,
            expected_revision=expected_revision,
        )
        _require_mutation_success(request, result, catalog)
        log_audit_event(request, f"DELETE_{audit_prefix}", resolved_id)
        return create_no_content_response()

    @router.delete(path, name=f"reset_{scope}_presets", dependencies=dependencies)
    async def reset_presets(
        request: Request,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        require_reset_query(request, catalog)
        deleted = await resolve_repository(api_context).reset_presets(current_user["id"])
        log_audit_event(request, f"RESET_{audit_prefix}S", library_target, {"deleted": deleted})
        return JSONResponse(content={"deleted": deleted})
