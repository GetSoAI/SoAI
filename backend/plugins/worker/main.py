"""SoAI - Plugin worker process entrypoint [backend/plugins/worker/main.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os

from core.bootstrap.launch_console import emit
from core.errors.exceptions import ValidationError
from core.errors.public_projection import project_specific_public_exception
from core.ipc.ndjson_worker_handshake import connect_ndjson_ipc_worker_session
from core.ipc.stream_closing import close_ipc_writer
from core.logging.redaction import format_redacted_exception
from core.serialization.json_parsing import parse_json_value
from core.tasks.awaitable_cleanup import create_task_with_rejection_cleanup
from core.types.json import JSONDict
from core.validation.record_fields import require_json_object
from plugins.worker.ipc_client import PluginWorkerIpcClient
from plugins.worker.runtime import PluginWorkerRuntime

__all__ = ("main",)


def _load_bootstrap() -> JSONDict:
    payload = os.environ.get("SOAI_PLUGIN_WORKER_BOOTSTRAP", "")
    if not payload:
        raise ValidationError("Plugin worker bootstrap payload is missing.")
    return require_json_object(
        parse_json_value(payload, field="Plugin worker bootstrap payload"),
        label="Plugin worker bootstrap payload",
        build_error=ValidationError,
        invalid_message="Plugin worker bootstrap payload must be a JSON object.",
    )


async def _run_worker() -> None:
    bootstrap = _load_bootstrap()
    reader, writer, worker_id = await connect_ndjson_ipc_worker_session(
        worker_label="Plugin worker",
    )
    runtime_holder: dict[str, PluginWorkerRuntime] = {}

    async def handle_request(request_id: str, method: str, payload: JSONDict) -> JSONDict:
        runtime = runtime_holder.get("runtime")
        if runtime is None:
            raise ValidationError("Plugin runtime is not initialized.")
        return await runtime.handle_request(request_id, method, payload)

    async def handle_cancel(request_id: str) -> None:
        runtime = runtime_holder.get("runtime")
        if runtime is not None:
            await runtime.cancel_request(request_id)

    try:
        client = PluginWorkerIpcClient(
            reader=reader,
            writer=writer,
            request_handler=handle_request,
            cancel_handler=handle_cancel,
        )
        runtime = PluginWorkerRuntime(ipc_client=client, bootstrap=bootstrap)
        runtime_holder["runtime"] = runtime
        try:
            runtime.initialize()
            await client.run()
        finally:
            await runtime.close()
    finally:
        await close_ipc_writer(writer, worker_id=worker_id)


def main() -> int:
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        worker = create_task_with_rejection_cleanup(_run_worker(), loop=loop, name="plugin-worker")
        loop.run_until_complete(asyncio.wait((worker,)))
        if worker.cancelled():
            return 0
        failure = worker.exception()
        if failure is None:
            return 0
        if not isinstance(failure, Exception):
            raise failure
        public_error = project_specific_public_exception(failure)
        if public_error is not None:
            message = public_error.message
        elif isinstance(failure, ValidationError):
            message = "Plugin worker configuration or startup handshake is invalid."
        elif isinstance(failure, TimeoutError):
            message = "Plugin worker communication timed out."
        elif isinstance(failure, OSError):
            message = "Plugin worker could not access its runtime or IPC connection."
        else:
            message = "Plugin worker failed. Check the plugin settings and retry."
        emit("ERROR", f"{message}\n{format_redacted_exception(failure, failure.__traceback__)}")
        return 1
    finally:
        loop.close()


if __name__ == "__main__":
    raise SystemExit(main())
