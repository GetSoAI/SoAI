"""SoAI - Owned recipe provenance adoption [backend/database/repositories/tasks/studio_provenance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from functools import partial
from typing import TYPE_CHECKING, NoReturn

import aiosqlite

from core.errors.exceptions import NotFoundError, StateError
from core.files.commit_receipt import FileCommitReceipt
from core.media.image_contracts import ImageEditIntent, ImageUpscaleIntent
from core.media.image_request_errors import (
    build_image_request_unavailable_error,
    build_image_request_validation_error,
)
from core.studio.account_access import resolve_studio_artifact_access
from core.studio.image_publication import image_receipt_workspace_path
from core.studio.output_count import require_studio_output_index
from core.studio.recipe_provenance import validate_studio_provenance_references
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_integer import is_strict_int
from core.validation.strings import require_canonical_trimmed_json_text
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.read_transaction import run_read_transaction
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.studio_account_access import (
    require_studio_artifact_access,
    require_workspace_reference,
)
from database.repositories.tasks.studio_deletion_claims import (
    active_studio_deletion_claim_sql,
    build_studio_deletion_conflict,
    sync_has_active_studio_deletion_claim,
)
from database.repositories.tasks.studio_output_records import (
    load_recorded_studio_artifact,
    owned_studio_output_query,
    resolve_owned_studio_image,
)
from database.repositories.tasks.translation_admission import query_owned_translation

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest
    from database.core.sqlite_values import SQLiteRowDict
    from database.repositories.tasks.image_task_state import PersistedImageTaskState
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "resolve_saved_studio_output",
    "resolve_studio_recipe_provenance",
    "sync_require_studio_recipe_source",
    "sync_record_studio_input_lineage",
)


def _translation_unavailable() -> NotFoundError:
    return build_image_request_unavailable_error(
        "The selected translation is unavailable or has expired. Translate the prompt again.",
        param="translation.task_id",
        reason="translation_unavailable",
    )


def _require_saved_source_output(
    connection: sqlite3.Connection, user_id: int, task_id: str, index: int
) -> FileCommitReceipt:
    row = sync_fetch_one_as_dict(
        connection.execute(owned_studio_output_query(), (index, task_id, user_id))
    )
    if row is not None and sync_has_active_studio_deletion_claim(connection, task_id):
        raise build_studio_deletion_conflict((task_id,))
    receipt, workspace = resolve_saved_studio_output(
        row, resolve_owned_studio_image(row), task_id, index
    )
    require_studio_artifact_access(connection, user_id, workspace)
    return receipt


def resolve_saved_studio_output(
    row: SQLiteRowDict | None, owned: PersistedImageTaskState | None, task_id: str, index: JSONValue
) -> tuple[FileCommitReceipt, str]:
    if row is None or owned is None:
        raise build_image_request_unavailable_error(
            "The selected source_output task is unavailable. Select a saved Studio result you own.",
            param="source_output.task_id",
            reason="source_output_unavailable",
        )
    workspace = owned.recipe.publication_workspace
    saved = (
        load_recorded_studio_artifact(row, owned, task_id, index)
        if workspace is not None and is_strict_int(index)
        else None
    )
    if saved is None or saved.receipt is None or workspace is None:
        raise build_image_request_validation_error(
            "The selected source_output index has no saved image. Select a saved output of that task.",
            param="source_output.index",
            reason="source_output_not_saved",
        )
    return saved.receipt, workspace.reference


def sync_require_studio_recipe_source(
    connection: sqlite3.Connection, user_id: int, requested: ImageRequest, source: JSONDict
) -> FileCommitReceipt:
    if not isinstance(requested, ImageEditIntent | ImageUpscaleIntent):
        _raise_source_unsupported()
    receipt = _require_saved_source_output(
        connection, user_id, str(source["task_id"]), _source_index(source)
    )
    _require_source_receipt_matches_request(requested, receipt)
    return receipt


def _raise_source_unsupported() -> NoReturn:
    raise build_image_request_validation_error(
        "Generation has no input image, so it cannot use source_output. Remove source_output.",
        param="source_output",
        reason="source_output_unsupported",
    )


def _source_index(source: JSONDict) -> int:
    return require_studio_output_index(
        source.get("index"), error_message="Studio source index is invalid."
    )


def sync_record_studio_input_lineage(
    connection: sqlite3.Connection, task_id: str, input_index: int, source: JSONDict
) -> None:
    inserted = connection.execute(
        """INSERT INTO studio_input_lineage
           (task_id, input_index, source_task_id, source_output_index)
           SELECT child.task_id, ?, source.task_id, ?
           FROM unified_tasks AS child JOIN unified_tasks AS source ON source.user_id = child.user_id
           WHERE child.task_id = ? AND source.task_id = ?""",
        (
            require_studio_output_index(
                input_index, error_message="Studio input index is invalid."
            ),
            _source_index(source),
            task_id,
            require_canonical_trimmed_json_text(
                source.get("task_id"), error_message="Studio source task ID is invalid."
            ),
        ),
    ).rowcount
    if inserted != 1:
        raise StateError("Studio input lineage requires a source with the same task owner.")


def _require_source_receipt_matches_request(
    requested: ImageEditIntent | ImageUpscaleIntent, receipt: FileCommitReceipt
) -> None:
    reference = (
        requested.references[0] if isinstance(requested, ImageEditIntent) else requested.source
    )
    reference_param = "references[0]" if isinstance(requested, ImageEditIntent) else "source"
    if reference.workspace_path.replace("\\", "/") != image_receipt_workspace_path(receipt):
        raise build_image_request_validation_error(
            f"{reference_param}.workspace_path must be the saved path of the selected source_output.",
            param=f"{reference_param}.workspace_path",
            reason="source_output_mismatch",
        )
    if reference.expected_sha256 != receipt.sha256_hex:
        raise build_image_request_validation_error(
            f"{reference_param}.expected_sha256 must be the recorded SHA-256 of the selected source_output.",
            param=f"{reference_param}.expected_sha256",
            reason="source_output_mismatch",
        )


async def _resolve(
    connection: aiosqlite.Connection, *, user_id: int, requested: ImageRequest, references: JSONDict
) -> JSONDict:
    references = validate_studio_provenance_references(references)
    result: JSONDict = {"references": references}
    source = references.get("source_output")
    if is_json_dict(source):
        if not isinstance(requested, ImageEditIntent | ImageUpscaleIntent):
            _raise_source_unsupported()
        task_id = str(source["task_id"])
        index = _source_index(source)
        row = await query_one_to_dict(
            connection, owned_studio_output_query(), (index, task_id, user_id)
        )
        if (
            row is not None
            and await query_one_to_dict(
                connection, f"SELECT 1 WHERE {active_studio_deletion_claim_sql('?')}", (task_id,)
            )
            is not None
        ):
            raise build_studio_deletion_conflict((task_id,))
        receipt, workspace = resolve_saved_studio_output(
            row, resolve_owned_studio_image(row), task_id, index
        )
        resolved = resolve_studio_artifact_access(
            *await read_human_account_policy(connection, user_id)
        )
        require_workspace_reference(resolved, workspace)
        _require_source_receipt_matches_request(requested, receipt)
        result["source_output"] = {**source, "sha256": receipt.sha256_hex}
    translation = references.get("translation")
    if is_json_dict(translation):
        if isinstance(requested, ImageUpscaleIntent):
            raise build_image_request_validation_error(
                "Upscaling has no prompt, so it cannot adopt a translation. Remove translation.",
                param="translation",
                reason="translation_unsupported",
            )
        task_id = str(translation["task_id"])
        try:
            projection, manifest = await query_owned_translation(
                connection, user_id=user_id, task_id=task_id
            )
        except NotFoundError as exception:
            raise _translation_unavailable() from exception
        translated = projection["result"]
        if (
            projection["status"] != "completed"
            or manifest is None
            or not is_json_dict(translated)
            or translated.get("outcome") != "complete"
        ):
            raise build_image_request_validation_error(
                "The selected translation has not completed. Wait for it to finish or translate the prompt again.",
                param="translation.task_id",
                reason="translation_incomplete",
            )
        if translated.get("target_language") != "en":
            raise build_image_request_validation_error(
                "Image prompts can adopt only English translations. Translate the prompt into English.",
                param="translation.task_id",
                reason="translation_not_english",
            )
        items = translated.get("items")
        if not isinstance(items, list):
            raise build_image_request_validation_error(
                "The selected translation has no translated items. Translate the prompt again.",
                param="translation.task_id",
                reason="translation_incomplete",
            )
        adopted: JSONDict = {
            "task_id": task_id,
            "model": manifest.request.model,
            "binding": projection["binding"],
            "execution_provenance": translated["execution_provenance"],
            "source_language": manifest.request.source_language,
            "target_language": manifest.request.target_language,
        }
        for field, prompt in (
            ("positive_item_id", requested.prompt),
            ("negative_item_id", requested.parameters.get("negative_prompt")),
        ):
            item_id = translation.get(field)
            if item_id is None:
                continue
            item = next(
                (entry for entry in items if is_json_dict(entry) and entry.get("id") == item_id),
                None,
            )
            original = next(
                (entry for entry in manifest.request.items if entry.id == item_id), None
            )
            if not is_json_dict(item) or original is None:
                raise build_image_request_validation_error(
                    f"translation.{field} does not name an item of the selected translation.",
                    param=f"translation.{field}",
                    reason="translation_item_unavailable",
                )
            if item.get("translated_text") != prompt:
                raise build_image_request_validation_error(
                    "The submitted prompt must equal the selected translated text. Use the translation unchanged or remove translation.",
                    param="prompt" if field == "positive_item_id" else "parameters.negative_prompt",
                    reason="translation_prompt_mismatch",
                )
            adopted[field] = {
                "id": original.id,
                "original_text": original.text,
                "effective_text": prompt,
            }
        result["translation"] = adopted
    return result


async def resolve_studio_recipe_provenance(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    requested: ImageRequest,
    references: JSONDict,
) -> JSONDict:
    return await self.core.reader.execute_read(
        run_read_transaction,
        partial(_resolve, user_id=user_id, requested=requested, references=references),
    )
