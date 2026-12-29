"""SoAI - Parameter reload matching for task tracking [backend/orchestrator/lifecycle/task_tracking/param_matching.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.config.reload_policy import filter_reload_parameters
from core.errors.exceptions import StateError
from core.models.protocols import ParameterManagerProtocol
from core.types.json import JSONDict

__all__ = ("check_reload_params_match",)


async def check_reload_params_match(
    plugin_name: str,
    loaded_params: JSONDict | None,
    request_params: JSONDict,
    param_manager: ParameterManagerProtocol,
) -> bool:
    if not loaded_params and not request_params:
        return True
    schema = await param_manager.get_all_parameters_for_plugin(plugin_name)
    if not isinstance(schema, dict):
        raise StateError(
            "Parameter schema must be a dict.",
            operation="orchestrator.task_tracking.get_reload_parameters",
            details={"plugin_name": plugin_name, "schema_type": type(schema).__name__},
        )
    return filter_reload_parameters(schema, loaded_params) == filter_reload_parameters(
        schema, request_params
    )
