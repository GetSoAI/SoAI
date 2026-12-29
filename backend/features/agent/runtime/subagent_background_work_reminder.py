"""SoAI - Subagent running background work reminder [backend/features/agent/runtime/subagent_background_work_reminder.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from core.openai.internal_retry_prompt import build_internal_retry_user_message
from core.prompts.system_prompts import render_text_prompt_template_v1
from features.agent.runtime.turn_iteration_policy_state import copy_turn_iteration_policy_state
from features.agent.runtime.turn_iteration_policy_types import (
    TurnIterationAction,
    TurnIterationDecision,
    TurnIterationPolicyConfig,
    is_next_iteration_blocked,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("remind_about_running_background_work",)

_REMINDER_PROMPT_ID = "agent.subagent.background_work_reminder.v1"


def _build_reminder_message(session_ids: tuple[int, ...]) -> JSONDict:
    return build_internal_retry_user_message(
        render_text_prompt_template_v1(
            _REMINDER_PROMPT_ID,
            {"SESSION_IDS": ", ".join(str(session_id) for session_id in session_ids)},
        ),
    )


def remind_about_running_background_work(
    *,
    decision: TurnIterationDecision,
    config: TurnIterationPolicyConfig,
    iteration_index: int,
    running_session_ids_reader: Callable[[], tuple[int, ...]] | None,
) -> TurnIterationDecision:
    if (
        decision.action != TurnIterationAction.COMPLETE
        or running_session_ids_reader is None
        or decision.next_state.background_work_reminded
        or is_next_iteration_blocked(
            iteration_index=iteration_index,
            max_iterations=config.max_iterations,
        )
    ):
        return decision
    session_ids = running_session_ids_reader()
    if not session_ids:
        return decision
    return TurnIterationDecision(
        action=TurnIterationAction.RETRY_REQUIRED_VISIBLE_OUTPUT,
        next_state=copy_turn_iteration_policy_state(
            decision.next_state,
            background_work_reminded=True,
        ),
        retry_message=_build_reminder_message(session_ids),
        reached_max_iterations=False,
        terminal_status=None,
        terminal_error_message=None,
        terminal_error_type=None,
        next_output_publication_mode=decision.next_output_publication_mode,
    )
