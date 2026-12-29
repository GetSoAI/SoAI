"""SoAI - Immutable accepted image recipes [backend/core/studio/image_recipe.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_request_codec import decode_image_request, encode_image_request
from core.media.image_request_delivery import read_image_delivery_framing
from core.studio.accepted_candidate import ImageAcceptedCandidate
from core.studio.delivery_encoding import StudioDeliveryEncoding, read_studio_delivery_fields
from core.studio.history_search import STUDIO_IMAGE_SCOPE, build_studio_history_fields
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.studio.original_edit_delivery import OriginalEditDelivery
from core.studio.output_count import STUDIO_TOTAL_COUNT_FIELD, require_studio_total_count
from core.studio.recipe_provenance import (
    validate_studio_origin,
    validate_studio_provenance_references,
)
from core.studio.resource_budget import ImageResourceBudget
from core.studio.submission import studio_request_fingerprint
from core.studio.workspace_binding import ImageWorkspaceBinding
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_json_list

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest
    from core.media.image_encoding import ImageEncodedFormat
    from core.studio.input_assets import ImageTaskAssets

__all__ = ("ImageRecipeRecord",)


@dataclass(frozen=True, slots=True)
class ImageRecipeRecord:
    requested: ImageRequest
    effective_request: FrozenJsonDict
    accepted_candidates: tuple[ImageAcceptedCandidate, ...]
    resources: ImageResourceBudget
    publication_workspace: ImageWorkspaceBinding | None = None
    provenance: FrozenJsonDict | None = None
    requested_delivery_encoding: StudioDeliveryEncoding | None = None
    default_delivery_format: ImageEncodedFormat | None = None
    original_delivery: OriginalEditDelivery | None = None

    def __post_init__(self) -> None:
        if self.effective_request.get("_request_type") != self.requested.operation:
            raise ValidationError("Accepted image recipe operation differs from its request.")
        if (
            read_image_delivery_framing(self.effective_request) is not None
            and self.publication_workspace is None
        ):
            raise ValidationError("Image delivery framing requires Studio publication authority.")
        if self.total_count is not None and (
            self.requested.operation == "image_upscale"
            or "image_count" in self.requested.parameters
        ):
            raise ValidationError("Counted image recipe has incompatible request fields.")
        if self.provenance is not None and "origin" in self.provenance:
            validate_studio_origin(self.provenance["origin"])
        if self.delivery_encoding is not None and self.publication_workspace is None:
            raise ValidationError("Accepted image delivery format has no publication authority.")
        if self.default_delivery_format is not None and (
            self.default_delivery_format != "image/jpeg"
            or self.requested_delivery_encoding is not None
        ):
            raise ValidationError("Accepted image delivery default is inconsistent.")
        identities = tuple(
            candidate.snapshot.universal_id for candidate in self.accepted_candidates
        )
        if not identities or len(set(identities)) != len(identities):
            raise ValidationError("Image recipes require unique ordered accepted members.")
        if any(
            candidate.snapshot.binding.operation != self.requested.operation
            for candidate in self.accepted_candidates
        ):
            raise ValidationError("Accepted image members differ from the requested operation.")

    @property
    def delivery_encoding(self) -> StudioDeliveryEncoding | None:
        if self.requested_delivery_encoding is not None:
            return self.requested_delivery_encoding
        if self.default_delivery_format is not None:
            return StudioDeliveryEncoding(self.default_delivery_format)
        return None

    def encode_requested(self) -> JSONDict:
        fields = encode_image_request(self.requested)
        if self.requested_delivery_encoding is not None:
            fields.update(self.requested_delivery_encoding.request_fields())
        return fields

    @property
    def total_count(self) -> int | None:
        if STUDIO_TOTAL_COUNT_FIELD not in self.effective_request:
            return None
        return require_studio_total_count(self.effective_request[STUDIO_TOTAL_COUNT_FIELD])

    @property
    def submission_fingerprint(self) -> str:
        references: JSONValue = (
            self.provenance.get("references") if self.provenance is not None else {}
        )
        return studio_request_fingerprint(
            (
                self.original_delivery.pending_request(self.requested)
                if self.original_delivery is not None
                else self.requested
            ),
            validate_studio_provenance_references(references),
            total_count=self.total_count,
            delivery_encoding=self.requested_delivery_encoding,
            original_delivery=self.original_delivery,
        )

    def validate_assets(self, assets: ImageTaskAssets) -> None:
        assets.validate_request(self.requested)
        if self.original_delivery is not None:
            self.original_delivery.validate_accepted(self.requested, assets)

    def selected_candidate(self, snapshot: ImageExecutionSnapshot) -> ImageAcceptedCandidate:
        candidate = next(
            (
                candidate
                for candidate in self.accepted_candidates
                if candidate.snapshot.universal_id == snapshot.universal_id
            ),
            None,
        )
        if candidate is None or not candidate.snapshot.matches_artifact_binding(snapshot):
            raise ValidationError("Image execution differs from its accepted member binding.")
        return candidate

    def history_fields(self) -> JSONDict:
        provenance = self.provenance
        translation = provenance.get("translation") if provenance is not None else None
        positive = translation.get("positive_item_id") if is_json_dict(translation) else None
        original_text = positive.get("original_text") if is_json_dict(positive) else None
        return build_studio_history_fields(
            scope=STUDIO_IMAGE_SCOPE,
            operation=self.requested.operation,
            model=self.requested.model,
            prompt=(self.requested.prompt if self.requested.operation != "image_upscale" else None),
            translation=original_text if isinstance(original_text, str) else None,
            requested_outputs=self.total_count or 1,
        )

    def to_dict(self) -> JSONDict:
        return {
            "provenance": dict(self.provenance) if self.provenance is not None else None,
            "requested": self.encode_requested(),
            **(
                {"default_delivery_format": "jpeg"}
                if self.default_delivery_format is not None
                else {}
            ),
            **(
                {"original_delivery": self.original_delivery.to_dict()}
                if self.original_delivery is not None
                else {}
            ),
            "effective_request": dict(self.effective_request),
            "accepted_candidates": [candidate.to_dict() for candidate in self.accepted_candidates],
            "resources": self.resources.to_dict(),
            "publication_workspace": (
                self.publication_workspace.to_dict()
                if self.publication_workspace is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageRecipeRecord:
        if not is_json_dict(value) or set(value) - {
            "default_delivery_format",
            "original_delivery",
        } != {
            "provenance",
            "requested",
            "effective_request",
            "publication_workspace",
            "accepted_candidates",
            "resources",
        }:
            raise ValidationError("Image recipe fields are invalid.")
        effective = value["effective_request"]
        if not is_json_dict(effective):
            raise ValidationError("Accepted image recipe requires an effective request.")
        workspace = value["publication_workspace"]
        provenance = value["provenance"]
        if provenance is not None and not is_json_dict(provenance):
            raise ValidationError("Image recipe provenance is invalid.")
        requested = value["requested"]
        if not is_json_dict(requested):
            raise ValidationError("Accepted image recipe requires its requested fields.")
        fields = dict(requested)
        explicit = read_studio_delivery_fields(fields)
        if "default_delivery_format" in value and value["default_delivery_format"] != "jpeg":
            raise ValidationError("Image recipe delivery default is invalid.")
        return cls(
            decode_image_request(fields),
            freeze_json_dict(effective),
            tuple(
                ImageAcceptedCandidate.from_dict(entry)
                for entry in require_json_list(
                    value["accepted_candidates"],
                    label="accepted_candidates",
                    build_error=ValidationError,
                )
            ),
            ImageResourceBudget.from_dict(value["resources"]),
            ImageWorkspaceBinding.from_dict(workspace) if workspace is not None else None,
            freeze_json_dict(provenance) if provenance is not None else None,
            explicit,
            "image/jpeg" if "default_delivery_format" in value else None,
            (
                OriginalEditDelivery.from_dict(value["original_delivery"])
                if "original_delivery" in value
                else None
            ),
        )
