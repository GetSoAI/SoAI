"""SoAI - Agent turn cancellation WebUI route registration [backend/features/api/routes/webui/conversation_agent_cancel_route.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fastapi import Depends, Request

from core.agent.turn_scope_values import TURN_SCOPE_ROOT
from core.agent.turn_snapshot import require_agent_turn_snapshot
from core.chat.execution_identity import (
    agent_turn_stop_request_id,
    resolve_conversation_input_request_id,
)
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.conversation_access import require_conversation_access_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import raise_conflict, raise_not_found
from features.api.runtime.webui_records import webui_fetch_or_404
from features.api.schemas.agent_state import AgentTurnCancelRequest, AgentTurnCancelResponse
from features.chat.conversation_stream_cancellation_operation import accept_chat_stream_cancellation

__all__ = ("register_cancel_route",)


def register_cancel_route(routers: ApiRouters) -> None:
    @routers.webui.post(
        "/conversations/{conv_id}/agent/turns/{turn_id}/cancel",
        response_model=AgentTurnCancelResponse,
    )
    async def cancel_agent_turn(
        request: Request,
        conv_id: str,
        turn_id: str,
        payload: AgentTurnCancelRequest,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> AgentTurnCancelResponse:
        conversation_context = await require_conversation_access_context(
            request,
            api_context=api_context,
            conv_id=conv_id,
            user_id=current_user["id"],
        )
        turn_record = await webui_fetch_or_404(
            request,
            api_context.dependencies.database_agent_turns.get_turn(
                conv_id=conversation_context.resolved_conv_id,
                user_id=current_user["id"],
                turn_id=turn_id,
            ),
            message="Agent turn not found.",
        )
        turn_snapshot = require_agent_turn_snapshot(turn_record)
        if turn_snapshot.turn_id != turn_id or turn_snapshot.turn_scope != TURN_SCOPE_ROOT:
            raise_not_found(request, "Agent turn not found.")
        status = turn_snapshot.status
        if status != "running":
            return AgentTurnCancelResponse(
                conv_id=conversation_context.resolved_conv_id,
                turn_id=turn_id,
                iteration_index=turn_snapshot.iteration_index,
                sequence=turn_snapshot.sequence,
                status="already_terminal",
                terminal_status=status,
            )
        cancellation_ids: list[str] = []
        for candidate in (
            turn_snapshot.turn_cancellation_id,
            turn_snapshot.active_inference_cancellation_id,
        ):
            if candidate is None:
                continue
            if candidate in cancellation_ids:
                continue
            cancellation_ids.append(candidate)
        if not cancellation_ids:
            raise_conflict(request, "No cancellable operation was found for this turn.")
        conv_id = conversation_context.resolved_conv_id
        user_id = current_user["id"]
        dependencies = api_context.dependencies
        runtime = await dependencies.chat_stream_registry.get(user_id=user_id, conv_id=conv_id)
        request_id = agent_turn_stop_request_id(turn_id)
        if runtime is not None and runtime.agent_turn_id == turn_id:
            request_id = runtime.request_id
        else:
            inputs = await dependencies.database_input_queue.list_active_inputs(
                conv_id=conv_id, user_id=user_id
            )
            for entry in inputs:
                input_id = entry.get("input_id")
                if (
                    entry.get("agent_turn_id") == turn_id
                    and entry.get("state") in {"materializing", "running", "input_required"}
                    and isinstance(input_id, str)
                ):
                    request_id = resolve_conversation_input_request_id(
                        input_id, entry.get("request_id")
                    )
                    break
        shared_stop = await accept_chat_stream_cancellation(
            api_dependencies=dependencies,
            context=request.state.context,
            user_id=user_id,
            conv_id=conv_id,
            request_id=request_id,
            force_pending_steers=payload.force_pending_steers,
            agent_turn_id=turn_id,
            reason="Agent turn cancellation requested.",
        )
        if shared_stop.status == "superseded":
            raise_conflict(request, "The requested agent turn is no longer current.")
        return AgentTurnCancelResponse(
            conv_id=conversation_context.resolved_conv_id,
            turn_id=turn_id,
            iteration_index=turn_snapshot.iteration_index,
            sequence=turn_snapshot.sequence,
            status=shared_stop.status,
            terminal_status=shared_stop.terminal_status,
            cancellation_ids=(
                cancellation_ids if shared_stop.status == "cancellation_requested" else None
            ),
            terminated_shell_sessions=0 if shared_stop.status == "cancellation_requested" else None,
        )
