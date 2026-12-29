"""SoAI - Tool call name normalization and live result policy [backend/core/tool_calls/tool_name_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "normalize_tool_leaf_name",
    "tool_call_has_shell_session_output",
    "tool_call_running_result_is_detail_hydrated",
)

_SHELL_SESSION_TOOL_NAMES: frozenset[str] = frozenset({"shell", "shell_write_stdin", "shell_wait"})

_ADDITIONAL_DETAIL_HYDRATED_RUNNING_RESULT_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "subagent_spawn",
        "read_video",
        "hardware_benchmark",
    },
)


def normalize_tool_leaf_name(tool_name: str) -> str:
    normalized_tool_name = "_".join(tool_name.strip().lower().split())
    return normalized_tool_name.rsplit(".", 1)[-1]


def tool_call_running_result_is_detail_hydrated(tool_name: str) -> bool:
    return (
        tool_call_has_shell_session_output(tool_name)
        or normalize_tool_leaf_name(tool_name)
        in _ADDITIONAL_DETAIL_HYDRATED_RUNNING_RESULT_TOOL_NAMES
    )


def tool_call_has_shell_session_output(tool_name: str) -> bool:
    return normalize_tool_leaf_name(tool_name) in _SHELL_SESSION_TOOL_NAMES
