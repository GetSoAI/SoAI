"""SoAI - Plugin worker request dispatching [backend/plugins/worker/request_dispatcher.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable
from threading import Event, get_ident

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.deadlines import deadline_after
from core.errors.backend_lifecycle import BackendRebootRequired
from core.errors.exceptions import ValidationError
from core.models.discovery_context import ModelDiscoveryContext
from core.models.discovery_snapshot import encode_model_discovery_result
from core.plugins.base_plugin import BasePlugin
from core.serialization.json import normalize_for_json
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict, is_str_list
from core.validation.strict_numbers import require_positive_int_strict
from plugins.worker.ipc_client import PluginWorkerIpcClient
from plugins.worker.payload_fields import (
    read_bool_field,
    read_dict_field,
    read_number_field,
    read_optional_str_field,
    read_worker_request_str_field,
)
from plugins.worker.runtime_adapters import WorkerRuntimeFlags
from plugins.worker.runtime_callbacks import build_json_callback, build_text_callback
from plugins.worker.runtime_loader import read_model_map
from plugins.worker.runtime_payloads import (
    class_fields,
    update_runtime_flags_from_payload,
)
from plugins.worker.serialization import decode_model_context, decode_request_context
from plugins.worker.simple_request_dispatch import dispatch_simple_plugin_call
from plugins.worker.storage_scope import WorkerStorageScopeState
from plugins.worker.stream_protocol import (
    PLUGIN_STREAM_RESPONSE_KEY,
    encode_stream_chunk_event,
    encode_stream_end_event,
)

__all__ = ("PluginWorkerRequestDispatcher",)

WORKER_FIELD_LABEL = "Worker request field"


class PluginWorkerRequestDispatcher:
    def __init__(
        self,
        *,
        ipc_client: PluginWorkerIpcClient,
        shutdown_events: dict[str, asyncio.Event],
        runtime_flags: WorkerRuntimeFlags,
        storage_scope_state: WorkerStorageScopeState,
    ) -> None:
        self._ipc_client = ipc_client
        self._shutdown_events = shutdown_events
        self._runtime_flags = runtime_flags
        self._storage_scope_state = storage_scope_state
        self._discovery_reports: dict[tuple[str, int], asyncio.Future[None]] = {}

    async def cancel_request(self, request_id: str) -> None:
        event = self._shutdown_events.get(request_id)
        if event is not None:
            event.set()

    async def dispatch(
        self,
        plugin: BasePlugin,
        *,
        request_id: str,
        method: str,
        payload: JSONDict,
    ) -> JSONDict:
        if method == "call.acknowledge_discovery_report":
            channel = read_worker_request_str_field(payload, "report_channel")
            sequence = require_positive_int_strict(
                payload.get("sequence"), error_message="Invalid discovery acknowledgement sequence."
            )
            completion = self._discovery_reports.get((channel, int(sequence)))
            if completion is not None and not completion.done():
                completion.set_result(None)
            return {"value": completion is not None}
        if method == "bootstrap.surface":
            return await self._surface(plugin)
        if method == "call.update_runtime_flags":
            update_runtime_flags_from_payload(self._runtime_flags, payload)
            return {"value": {}}
        if method == "call.get_default_configuration":
            return {"value": await plugin.get_default_configuration()}
        if method == "call.discover_models" and "discovery_timeout_sec" in payload:
            return await self._discover_models(plugin, request_id=request_id, payload=payload)
        if method == "call.refresh_runtime_configuration":
            return {"value": await plugin.refresh_runtime_configuration()}
        if method == "call.validate_runtime_configuration":
            inventory = (
                freeze_json_dict(
                    read_dict_field(payload, "gpu_inventory", label=WORKER_FIELD_LABEL)
                )
                if payload.get("gpu_inventory") is not None
                else None
            )
            await plugin.validate_runtime_configuration(
                freeze_json_dict(
                    read_dict_field(payload, "current_config", label=WORKER_FIELD_LABEL)
                ),
                freeze_json_dict(
                    read_dict_field(payload, "proposed_config", label=WORKER_FIELD_LABEL)
                ),
                freeze_json_dict(
                    read_dict_field(payload, "capabilities", label=WORKER_FIELD_LABEL)
                ),
                inventory,
            )
            return {"value": None}
        if method == "call.get_parameter_schema":
            return {"value": await plugin.get_parameter_schema()}
        if method == "call.check_system_dependencies":
            return {"value": await plugin.check_system_dependencies()}
        if method in {"call.install_backend", "call.update_backend"}:
            return await self._backend_lifecycle(plugin, request_id, method, payload)
        if method == "call.remove_backend":
            callback = build_text_callback(self._ipc_client, request_id)
            delete_models = read_bool_field(payload, "delete_models", label=WORKER_FIELD_LABEL)
            if "retirement_id" not in payload:
                return {"value": await plugin.remove_backend(callback, delete_models)}
            retirement_id = read_worker_request_str_field(payload, "retirement_id")

            async def retire() -> None:
                result = await self._ipc_client.request_host(
                    "plugin_manager.retire_backend_resources", {"retirement_id": retirement_id}
                )
                if set(result) != {"value"} or result["value"] is not True:
                    raise ValidationError("Backend retirement was not confirmed.")

            with plugin.backend_retirement_scope(retire):
                removed = await cancellation_cleanup(
                    plugin.remove_backend(callback, delete_models),
                    retain_resources_until_complete=True,
                )
                return {"value": removed}
        if method == "call.download_model":
            return await self._download_model(plugin, request_id=request_id, payload=payload)
        if method == "call.get_model_download_plan":
            return {"value": await self._get_model_download_plan(plugin, payload=payload)}
        if method == "call.delete_model":
            return await self._delete_model(plugin, request_id=request_id, payload=payload)
        if method == "call.handle_request":
            return await self._handle_inference(plugin, request_id=request_id, payload=payload)
        return await dispatch_simple_plugin_call(plugin, method=method, payload=payload)

    async def _discover_models(
        self, plugin: BasePlugin, *, request_id: str, payload: JSONDict
    ) -> JSONDict:
        channel = read_worker_request_str_field(payload, "report_channel")
        callback = build_json_callback(self._ipc_client, request_id)

        async def emit(report: JSONDict) -> None:
            sequence = require_positive_int_strict(
                report.get("sequence"), error_message="Invalid discovery report sequence."
            )
            key = (channel, int(sequence))
            completion: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._discovery_reports[key] = completion
            try:
                await callback(report)
                await completion
            finally:
                self._discovery_reports.pop(key, None)

        invalidations = payload.get("invalidated_paths", [])
        if not is_str_list(invalidations):
            raise ValidationError("Discovery invalidations must be paths.")
        context = ModelDiscoveryContext(
            emit=emit,
            cancellation_event=Event(),
            deadline=deadline_after(
                float(read_number_field(payload, "discovery_timeout_sec", label=WORKER_FIELD_LABEL))
            ),
            loop=asyncio.get_running_loop(),
            loop_thread_id=get_ident(),
            invalidated_paths=tuple(invalidations),
        )
        try:
            discovered = await plugin.discover_models(
                read_model_map(payload, "existing_models"), discovery_context=context
            )
            value = encode_model_discovery_result(discovered)
            return {"value": normalize_for_json(value), "last_report_sequence": context.sequence}
        except TaskCancelledError as exception:
            raise asyncio.CancelledError() from exception
        finally:
            context.cancellation_event.set()

    async def _backend_lifecycle(
        self, plugin: BasePlugin, request_id: str, method: str, payload: JSONDict
    ) -> JSONDict:
        shutdown_event = asyncio.Event()
        self._shutdown_events[request_id] = shutdown_event
        try:
            with plugin.backend_lifecycle_cancellation_scope(shutdown_event):
                callback = build_text_callback(self._ipc_client, request_id)
                variant = read_worker_request_str_field(payload, "backend_variant_id")
                if method == "call.install_backend":
                    try:
                        result = await plugin.install_backend(callback, variant)
                    except BackendRebootRequired as signal:
                        if (
                            type(plugin).SUPPORTS_BACKEND_INSTALL_REBOOT is not True
                            or type(plugin).SUPPORTS_BACKEND_INSTALLATION is not True
                            or signal.reason_code != BackendRebootRequired.reason_code
                        ):
                            raise ValidationError("Undeclared backend reboot request.") from signal
                        if shutdown_event.is_set():
                            raise asyncio.CancelledError() from signal
                        return {"value": {"install_reboot": signal.reason_code}}
                    if not isinstance(result, bool):
                        raise ValidationError("Plugin installation must return a boolean.")
                else:
                    result = await plugin.update_backend(callback, variant)
                return {"value": result}
        except TaskCancelledError as exception:
            raise asyncio.CancelledError() from exception
        finally:
            self._shutdown_events.pop(request_id, None)

    async def _surface(self, plugin: BasePlugin) -> JSONDict:
        plugin_class = type(plugin)
        return {
            "class_fields": class_fields(plugin_class),
            "default_configuration": await plugin.get_default_configuration(),
            "parameter_schema": await plugin.get_parameter_schema(),
            "openai_capabilities": plugin_class.get_openai_capabilities(),
            "supports_backend_install_reboot": plugin_class.SUPPORTS_BACKEND_INSTALL_REBOOT,
            "supports_image_step_progress": plugin_class.SUPPORTS_IMAGE_STEP_PROGRESS,
            "models_directory": plugin.get_models_directory(),
            "log_file_path": plugin.get_log_file_path(),
        }

    async def _download_model(
        self,
        plugin: BasePlugin,
        *,
        request_id: str,
        payload: JSONDict,
    ) -> JSONDict:
        shutdown_event = asyncio.Event()
        self._shutdown_events[request_id] = shutdown_event
        try:
            with self._storage_scope_state.active_scope(
                read_optional_str_field(
                    payload,
                    "active_disk_reservation_scope",
                    label=WORKER_FIELD_LABEL,
                ),
                read_optional_str_field(
                    payload,
                    "active_disk_reservation_root",
                    label=WORKER_FIELD_LABEL,
                ),
            ):
                result = await plugin.download_model(
                    read_worker_request_str_field(payload, "model_id"),
                    read_optional_str_field(payload, "quantization", label=WORKER_FIELD_LABEL),
                    build_json_callback(self._ipc_client, request_id),
                    shutdown_event,
                )
        finally:
            self._shutdown_events.pop(request_id, None)
        return {"value": normalize_for_json(result)}

    async def _get_model_download_plan(
        self,
        plugin: BasePlugin,
        *,
        payload: JSONDict,
    ) -> JSONDict:
        result = await plugin.get_model_download_plan(
            read_worker_request_str_field(payload, "model_id"),
            read_optional_str_field(payload, "quantization", label=WORKER_FIELD_LABEL),
        )
        return dict(result)

    async def _delete_model(
        self,
        plugin: BasePlugin,
        *,
        request_id: str,
        payload: JSONDict,
    ) -> JSONDict:
        shutdown_event = asyncio.Event()
        self._shutdown_events[request_id] = shutdown_event
        try:
            result = await plugin.delete_model(
                read_dict_field(payload, "model_info", label=WORKER_FIELD_LABEL),
                build_json_callback(self._ipc_client, request_id),
                shutdown_event,
            )
        finally:
            self._shutdown_events.pop(request_id, None)
        return {"value": normalize_for_json(result)}

    async def _handle_inference(
        self,
        plugin: BasePlugin,
        *,
        request_id: str,
        payload: JSONDict,
    ) -> JSONDict:
        request = read_dict_field(payload, "request_json", label=WORKER_FIELD_LABEL)
        context = decode_request_context(
            read_dict_field(payload, "context", label=WORKER_FIELD_LABEL)
        )
        if payload.get("image_step_progress") is True and plugin.SUPPORTS_IMAGE_STEP_PROGRESS:
            callback = build_json_callback(self._ipc_client, request_id)

            async def report_steps(completed_steps: int | None, total_steps: int | None) -> None:
                await callback({"completed_steps": completed_steps, "total_steps": total_steps})

            request = {**request, "_image_step_progress": True}
            context.image_step_reporter = report_steps
        result = await plugin.handle_request(
            request,
            context,
            decode_model_context(
                read_dict_field(payload, "model_context", label=WORKER_FIELD_LABEL),
            ),
        )
        if isinstance(result, AsyncIterable):
            async for chunk in result:
                await self._ipc_client.send_event(
                    encode_stream_chunk_event(request_id=request_id, chunk=chunk),
                )
            await self._ipc_client.send_event(encode_stream_end_event(request_id=request_id))
            return {PLUGIN_STREAM_RESPONSE_KEY: True}
        return {"value": normalize_for_json(result)}
