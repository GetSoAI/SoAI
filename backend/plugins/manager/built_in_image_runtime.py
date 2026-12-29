"""SoAI - In-process Core built-in image resize runtime behind the plugin instance contract [backend/plugins/manager/built_in_image_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import secrets
from typing import TYPE_CHECKING, ClassVar

from core.concurrency.cancellation import CancellationToken
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError
from core.media.built_in_image_execution import execute_built_in_image_request
from core.media.built_in_image_runtime import (
    BUILT_IN_IMAGE_RUNTIME_STATE,
    built_in_image_execution_declaration,
    built_in_image_parameter_schema,
)
from core.plugins.base_plugin_capabilities import build_openai_capabilities
from core.plugins.base_plugin_defaults import BasePluginDefaults
from core.studio.runtime_ownership import ImageRuntimeOwnership
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from plugins.manager.built_in_media_runtime import BuiltInMediaRuntime

if TYPE_CHECKING:
    from collections.abc import AsyncIterable

    from core.media.built_in_image_identity import BuiltInImageModel
    from core.plugins.protocols_instance import ModelContextProtocol
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict

__all__ = ("BuiltInImageRuntime",)


class _BuiltInCapabilities(BasePluginDefaults):
    SUPPORTS_CHAT_COMPLETIONS: ClassVar[bool] = False
    SUPPORTS_COMPLETIONS: ClassVar[bool] = False
    SUPPORTS_VISION: ClassVar[bool] = True


async def _stop(exception: Exception) -> None:
    del exception


class BuiltInImageRuntime(BuiltInMediaRuntime):
    RUNTIME_MEDIA = "image"
    DESCRIPTION_SOAIPLUGIN: str = "Built-in image resizing."
    MAX_CONCURRENT_REQUESTS: int | None = 2

    def __init__(self, model: BuiltInImageModel) -> None:
        self.model = model
        self.plugin_name = model.runtime
        self.install_path: str | None = None
        self.openai_capabilities: JSONDict = build_openai_capabilities(_BuiltInCapabilities)
        self.worker_generation = secrets.randbelow(JAVASCRIPT_SAFE_INTEGER_MAX) + 1

    def describe_worker_ownership(self) -> JSONDict:
        return {"worker_generation": self.worker_generation, "retained_workers": []}

    def acquire_image_runtime_ownership(
        self, expected_worker_generation: int
    ) -> ImageRuntimeOwnership:
        if expected_worker_generation != self.worker_generation:
            raise StateError("The built-in image runtime changed after this image was accepted.")
        stopped = asyncio.Event()
        stopped.set()
        return ImageRuntimeOwnership(
            self.worker_generation,
            _stop,
            stopped,
            self.validate_image_request_size,
            self._confirm_retained,
        )

    def validate_image_request_size(
        self, request_json: JSONDict, context: RequestContext, model_context: ModelContextProtocol
    ) -> None:
        del request_json, context, model_context

    async def _confirm_retained(self) -> bool:
        return True

    async def handle_request(
        self,
        request_json: JSONDict,
        context: RequestContext,
        model_context: ModelContextProtocol,
    ) -> JSONDict | AsyncIterable[bytes]:
        del context
        cancellation = CancellationToken(f"{self.plugin_name}-resize", owner=self.plugin_name)

        def cancel_resize() -> None:
            cancellation.cancel("The built-in image resize was cancelled.")

        return await run_joined_thread_call(
            execute_built_in_image_request,
            self.model,
            request_json,
            dict(model_context.parameters),
            cancellation,
            task_name="built-in-image-resize",
            retain_resources_until_complete=True,
            on_cancel=cancel_resize,
        )

    async def get_parameter_schema(self) -> JSONDict:
        return built_in_image_parameter_schema(self.model)

    async def get_status(self) -> JSONDict:
        return {
            "status": BUILT_IN_IMAGE_RUNTIME_STATE,
            "installed": True,
            "backend_variant_id": self.plugin_name,
            "local_image_model": self.model.model_id,
            "local_image_execution": built_in_image_execution_declaration(self.model).to_dict(),
        }
