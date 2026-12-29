"""SoAI - Ordered discovery reports outside the shared IPC reader [backend/plugins/worker/discovery_reports.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import uuid

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.models.discovery_budget import MODEL_DISCOVERY_TIMEOUT_MESSAGE
from core.models.discovery_context import ModelDiscoveryContext
from core.models.discovery_report import ModelDiscoveryReport
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import JSONDict
from plugins.worker.proxy_invocation import ProxyInvocationClient
from plugins.worker.proxy_payloads import decode_json_callback, payload_from_message

__all__ = ("request_with_discovery_reports",)


async def request_with_discovery_reports(
    calls: ProxyInvocationClient, payload: JSONDict, context: ModelDiscoveryContext
) -> JSONDict:
    channel = uuid.uuid4().hex
    request_payload: JSONDict = {
        **payload,
        "report_channel": channel,
        "invalidated_paths": list(context.invalidated_paths),
    }
    reports: asyncio.Queue[JSONDict | None] = asyncio.Queue(maxsize=1)
    fault: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    last_sequence = 0

    async def enqueue(message: JSONDict) -> None:
        if fault.done() or context.cancellation_event.is_set():
            return
        try:
            reports.put_nowait(decode_json_callback(message))
        except (ValidationError, asyncio.QueueFull):
            fault.set_result(None)

    async def consume() -> None:
        nonlocal last_sequence
        while not context.cancellation_event.is_set():
            report = await reports.get()
            if report is None:
                return
            observation = ModelDiscoveryReport.from_dict(report)
            if observation.sequence != last_sequence + 1:
                raise ValidationError("Plugin discovery reports arrived out of order.")
            await context.emit(report)
            last_sequence = observation.sequence
            if context.cancellation_event.is_set():
                return
            acknowledged = await calls.bool_call(
                "call.acknowledge_discovery_report",
                {"report_channel": channel, "sequence": last_sequence},
                timeout_sec=LOCAL_IO_TIMEOUT_SEC,
            )
            if not acknowledged and not context.cancellation_event.is_set():
                raise ValidationError("Plugin discovery report acknowledgement was rejected.")

    consumer = create_ephemeral_task(consume(), name="plugin-discovery-report-consumer")
    request = create_ephemeral_task(
        calls.request("call.discover_models", request_payload, event_handler=enqueue),
        name="plugin-discovery-request",
    )
    try:
        while True:
            context.raise_if_cancelled()
            done, _pending = await asyncio.wait(
                (consumer, request, fault),
                timeout=context.deadline.remaining_seconds(),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if done:
                break
            if context.deadline.expired():
                error = SoAITimeoutError(MODEL_DISCOVERY_TIMEOUT_MESSAGE)
                error.public_message = MODEL_DISCOVERY_TIMEOUT_MESSAGE
                raise error
        if fault in done:
            raise ValidationError("Plugin discovery report queue exceeded its negotiated limit.")
        if consumer in done:
            await consumer
            raise ValidationError("Plugin discovery report consumer ended before its request.")
        response = await request
        if reports.full():
            raise ValidationError("Plugin discovery completed with unacknowledged queued reports.")
        reports.put_nowait(None)
        await consumer
        terminal_sequence = payload_from_message(response).get("last_report_sequence")
        if (
            not isinstance(terminal_sequence, int)
            or isinstance(terminal_sequence, bool)
            or terminal_sequence != last_sequence
        ):
            raise ValidationError("Plugin discovery completed without settling every report.")
        return response
    finally:
        context.cancellation_event.set()

        async def settle() -> None:
            await cancel_and_await((request,), task_label="plugin discovery request")
            if not consumer.done() and reports.empty():
                reports.put_nowait(None)
            await consumer

        await uncancel_then_cleanup(settle(), retain_resources_until_complete=True)
        fault.cancel()
