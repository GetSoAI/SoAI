"""SoAI - Model-specific translation batch preparation [backend/features/translation/preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.exceptions import StateError, ValidationError
from core.models.model_context import ModelContext
from core.openai.capability_checks import is_openai_model_capability_supported
from core.openai.chat_responses_translation import translate_effective_chat_body_to_responses
from core.openai.chat_template_role_policy import (
    SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER,
    prepare_openai_request_for_chat_template_role_policy,
)
from core.openai.endpoint_request_contracts import OpenAIRequestBodyOperation
from core.openai.output_token_cap import (
    CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS,
    resolve_output_token_cap,
    with_output_token_cap_field,
)
from core.openai.request_features import prepare_buffered_chat_request
from core.openai.text_generation_eligibility import is_instruction_text_execution_permitted
from core.openai.token_accounting import count_prompt_occupancy_async
from core.openai.upstream_request_payloads import shape_openai_upstream_request_body
from core.translation.binding import build_translation_binding
from core.translation.contracts import (
    TranslationRequest,
)
from core.translation.manifest import (
    TranslationBatch,
    TranslationManifest,
)
from core.translation.request_errors import build_translation_request_error
from core.translation.segments import (
    TranslationBatchResult,
    TranslationSourcePlan,
)
from core.types.json import JSONDict
from core.types.json_value import copy_json_dict, require_json_dict
from features.translation.batch_planning import (
    plan_translation_batches,
    translation_context_margin,
    validate_translation_payload_size,
)
from features.translation.prompt_payloads import (
    build_translation_payload,
    build_translation_prompt,
    translation_reasoning_controls,
    validate_translation_settings,
)
from features.translation.result_validation import validate_translation_batch
from features.translation.segmentation import (
    plan_translation_source,
)

if TYPE_CHECKING:
    from core.models.protocols import ModelInformationServiceProtocol
    from core.openai.token_counter import PromptTokenCounter

__all__ = ("TranslationPreparationService", "TranslationPreparationServiceDependencies")


@dataclass(frozen=True, slots=True)
class TranslationPreparationServiceDependencies:
    models: ModelInformationServiceProtocol
    token_counter: PromptTokenCounter

    def __post_init__(self) -> None:
        require_dependencies(
            owner="TranslationPreparationServiceDependencies",
            models=self.models,
            token_counter=self.token_counter,
        )


class TranslationPreparationService:
    def __init__(self, deps: TranslationPreparationServiceDependencies) -> None:
        self._deps = deps

    build_payload = staticmethod(build_translation_payload)

    async def validate_output(
        self, manifest: TranslationManifest, batch: TranslationBatch, visible: str
    ) -> TranslationBatchResult:
        return await self._deps.token_counter.run_blocking(
            partial(
                validate_translation_batch,
                token_prefix=manifest.token_prefix,
                glossary=manifest.request.glossary,
            ),
            visible,
            batch.segments,
        )

    async def validate_invocation(
        self,
        manifest: TranslationManifest,
        batch: TranslationBatch,
        *,
        repair: bool,
        payload: JSONDict,
        context: ModelContext,
        dispatch_context: ModelContext,
        role_policy: str,
        responses: bool,
        omit_reasoning_effort: bool = False,
    ) -> int:
        expected_request = prepare_buffered_chat_request(
            build_translation_payload(
                manifest, batch, repair=repair, omit_reasoning_effort=omit_reasoning_effort
            )
        )
        if payload.get("chat_template_kwargs") != expected_request.get("chat_template_kwargs"):
            raise build_translation_request_error(
                ValidationError(
                    "The translator template settings changed the accepted reasoning controls."
                )
            )
        expected_request[SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER] = role_policy
        field = next(
            (name for name in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS if name in payload), None
        )
        if field is not None and not responses:
            rewritten = with_output_token_cap_field(expected_request, context.parameters, field)
            if rewritten is None:
                raise StateError("Translation output-token adaptation lost its contract.")
            expected_request, expected_parameters = rewritten
        else:
            expected_parameters = context.parameters
        expected_request, expected_parameters = (
            prepare_openai_request_for_chat_template_role_policy(
                request_json=expected_request,
                model_parameters=expected_parameters,
            )
        )
        expected = shape_openai_upstream_request_body(
            operation=OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE,
            source_model_id=manifest.binding.source_model_id,
            request_json=expected_request,
            model_parameters=expected_parameters,
        ).payload
        operation = OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE
        if responses:
            translation = translate_effective_chat_body_to_responses(expected)
            if translation is None:
                raise build_translation_request_error(
                    ValidationError(
                        "The translator settings cannot preserve this request through Responses."
                    )
                )
            expected = translation.body
            operation = OpenAIRequestBodyOperation.RESPONSES_CREATE
        request, parameters = prepare_openai_request_for_chat_template_role_policy(
            request_json=payload,
            model_parameters=dispatch_context.parameters,
        )
        effective = shape_openai_upstream_request_body(
            operation=operation,
            source_model_id=dispatch_context.source_model_id,
            request_json=request,
            model_parameters=parameters,
        ).payload
        if effective != expected or resolve_output_token_cap(effective) != batch.output_tokens:
            raise build_translation_request_error(
                ValidationError(
                    "The translator settings changed the dedicated translation request. Review model settings."
                )
            )
        await self._deps.token_counter.run_blocking(validate_translation_payload_size, effective)
        context_tokens = await self._deps.models.model_resolve_context_window(
            context.universal_id, effective_parameters=context.parameters
        )
        occupancy = await count_prompt_occupancy_async(
            prompt_token_counter=self._deps.token_counter,
            request_payload=effective,
        )
        if context_tokens is None:
            raise build_translation_request_error(
                ValidationError("The translator no longer has a confirmed context window.")
            )
        margin = translation_context_margin(context_tokens, occupancy.precision)
        if (
            occupancy.capped
            or occupancy.prompt_tokens + batch.output_tokens + margin > context_tokens
        ):
            raise build_translation_request_error(
                ValidationError(
                    "The effective translation request exceeds the translator context. Split the source."
                )
            )
        return occupancy.prompt_tokens

    async def plan_source(self, request: TranslationRequest) -> TranslationSourcePlan:
        return await self._deps.token_counter.run_blocking(plan_translation_source, request)

    async def prepare(
        self,
        request: TranslationRequest,
        model: JSONDict,
        context: ModelContext,
        *,
        source: TranslationSourcePlan | None = None,
    ) -> TranslationManifest:
        if not is_instruction_text_execution_permitted(model):
            raise build_translation_request_error(
                ValidationError("Select a model that follows text translation instructions.")
            )
        source = source if source is not None else await self.plan_source(request)
        reasoning_off, reasoning_on, native_toggle = translation_reasoning_controls(
            model, context.parameters
        )
        manifest = TranslationManifest(
            request,
            build_translation_binding(context, model),
            source.token_prefix,
            build_translation_prompt(),
            (),
            reasoning_off,
            reasoning_on,
            native_toggle,
            is_openai_model_capability_supported(model, "json_schema"),
            (
                copy_json_dict(
                    require_json_dict(
                        context.parameters["chat_template_kwargs"], label="template parameters"
                    )
                )
                if isinstance(context.parameters.get("chat_template_kwargs"), dict)
                else None
            ),
        )
        if not source.units:
            return manifest
        validate_translation_settings(context.parameters)
        context_tokens = await self._deps.models.model_resolve_context_window(
            context.universal_id, model_info=model, effective_parameters=context.parameters
        )
        if context_tokens is None or context_tokens < 512:
            raise build_translation_request_error(
                ValidationError("Set a supported context window for the selected translator.")
            )
        batches = await plan_translation_batches(
            self._deps.token_counter, manifest, source.units, context, context_tokens
        )
        return replace(manifest, batches=batches)
