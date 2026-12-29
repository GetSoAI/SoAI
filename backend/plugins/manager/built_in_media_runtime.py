"""SoAI - Common lifecycle of in-process media runtimes [backend/plugins/manager/built_in_media_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, NoReturn

from core.errors.exceptions import StateError
from plugins.worker.proxy_static_surface import ProxyPluginStaticSurface

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from core.models.discovery_context import ModelDiscoveryContext
    from core.models.discovery_snapshot import ModelDiscoverySnapshot
    from core.plugins.protocols_instance import (
        ModelContextProtocol,
        RemoteModelSearchResultProtocol,
    )
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict, JSONValue

__all__ = ("BuiltInMediaRuntime",)


class BuiltInMediaRuntime(ProxyPluginStaticSurface):
    NAME: str = "SoAI"
    AUTHOR_SOAIPLUGIN: str = "SoAI"
    PERSISTENT: bool = True
    RUNTIME_MEDIA: ClassVar[str]

    def _unsupported(self, operation: str = "this plugin operation") -> NoReturn:
        raise StateError(f"The built-in {self.RUNTIME_MEDIA} runtime does not support {operation}.")

    async def health_ping(self) -> tuple[bool, str]:
        return True, f"The built-in {self.RUNTIME_MEDIA} runtime is ready."

    def start(self) -> bool:
        return True

    async def start_with_model(
        self, model_context: ModelContextProtocol, context: RequestContext
    ) -> bool:
        del model_context, context
        return True

    async def stop(self) -> bool:
        return True

    async def cancel_task(self, task_id: str, context: RequestContext) -> tuple[bool, str]:
        del task_id, context
        return False, f"The built-in {self.RUNTIME_MEDIA} runtime has no native work to cancel."

    async def get_backend_process_pids(self) -> list[int]:
        return []

    def get_log_file_path(self) -> str | None:
        return None

    def get_models_directory(self) -> str:
        self._unsupported()

    async def get_default_configuration(self) -> JSONDict:
        return {}

    async def refresh_runtime_configuration(self) -> JSONDict:
        return {}

    async def validate_runtime_configuration(
        self,
        current_config: Mapping[str, JSONValue],
        proposed_config: Mapping[str, JSONValue],
        capabilities: Mapping[str, JSONValue],
        gpu_inventory: Mapping[str, JSONValue] | None,
    ) -> None:
        del current_config, proposed_config, capabilities, gpu_inventory
        self._unsupported()

    async def check_system_dependencies(self) -> tuple[bool, str]:
        return True, f"The built-in {self.RUNTIME_MEDIA} runtime has no system dependencies."

    async def install_backend(
        self, output_callback: Callable[[str], Awaitable[None] | None], backend_variant_id: str
    ) -> bool:
        del output_callback, backend_variant_id
        self._unsupported()

    async def update_backend(
        self, output_callback: Callable[[str], Awaitable[None] | None], backend_variant_id: str
    ) -> bool:
        del output_callback, backend_variant_id
        self._unsupported()

    async def remove_backend(
        self, output_callback: Callable[[str], Awaitable[None] | None], delete_models: bool
    ) -> bool:
        del output_callback, delete_models
        self._unsupported()

    async def discover_models(
        self,
        existing_models: dict[str, JSONDict] | None = None,
        *,
        discovery_context: ModelDiscoveryContext | None = None,
    ) -> dict[str, JSONDict] | ModelDiscoverySnapshot | None:
        del existing_models, discovery_context
        self._unsupported()

    async def get_available_variants(self, model_id: str) -> list[JSONDict]:
        del model_id
        return []

    async def cleanup_partial_installation(self) -> None:
        self._unsupported()

    async def get_windows_guest_plan(self, backend_variant_id: str) -> JSONDict:
        del backend_variant_id
        return {}

    async def download_model(
        self,
        model_id: str,
        quantization: str | None,
        output_callback: Callable[[JSONDict], Awaitable[None]],
        shutdown_event: asyncio.Event,
    ) -> tuple[bool, str] | tuple[bool, str, JSONDict | None]:
        del model_id, quantization, output_callback, shutdown_event
        self._unsupported()

    async def get_model_download_plan(self, model_id: str, quantization: str | None) -> JSONDict:
        del model_id, quantization
        self._unsupported()

    async def count_prompt_tokens(
        self,
        request_json: JSONDict,
        context: RequestContext,
        model_context: ModelContextProtocol,
    ) -> JSONDict:
        del request_json, context, model_context
        self._unsupported("prompt token counting")

    async def handle_embedding_request(
        self,
        request_json: JSONDict,
        context: RequestContext,
        model_context: ModelContextProtocol,
    ) -> JSONDict:
        del request_json, context, model_context
        self._unsupported("embedding requests")

    async def check_for_backend_update(self) -> JSONDict:
        self._unsupported()

    async def search_remote_models(
        self, query: str, limit: int = 10
    ) -> Sequence[RemoteModelSearchResultProtocol]:
        del query, limit
        self._unsupported()

    async def delete_model(
        self,
        model_info: JSONDict,
        output_callback: Callable[[JSONDict], Awaitable[None]],
        shutdown_event: asyncio.Event,
    ) -> tuple[bool, str]:
        del model_info, output_callback, shutdown_event
        self._unsupported()
