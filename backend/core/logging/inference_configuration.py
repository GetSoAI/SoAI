"""SoAI - Shared inference configuration log layout [backend/core/logging/inference_configuration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.types.json import is_json_dict

if TYPE_CHECKING:
    from core.logging.trace import TraceLogger
    from core.types.json import JSONValue

__all__ = ("log_inference_configuration",)


def _log_parameter_section(
    logger: TraceLogger,
    title: str,
    parameters: Mapping[str, str],
    definitions: Mapping[str, JSONValue],
    categories: Mapping[str, JSONValue],
) -> None:
    logger.info("  %s:", title)
    if not parameters:
        logger.info("    None")
        return
    grouped: dict[str, dict[str, str]] = defaultdict(dict)
    for name, value in parameters.items():
        definition = definitions.get(name)
        category = definition.get("category") if is_json_dict(definition) else None
        grouped[category if isinstance(category, str) else "other"][name] = value
    for category, values in sorted(grouped.items()):
        category_details = categories.get(category)
        default_title = category.replace("_", " ").capitalize()
        logger.info(
            "    %s:",
            (
                category_details.get("title", default_title)
                if is_json_dict(category_details)
                else default_title
            ),
        )
        for name, value in sorted(values.items()):
            logger.info("      - %s: %s", name, value)


def log_inference_configuration(
    logger: TraceLogger,
    *,
    plugin: str,
    model: str,
    trace_id: str,
    startup: Mapping[str, str],
    inference: Mapping[str, str],
    request_details: Mapping[str, str | int],
    schema: tuple[Mapping[str, JSONValue], Mapping[str, JSONValue]] | None,
) -> None:
    logger.info("*" * 80)
    logger.info(
        "%s",
        f" Executing on {plugin.upper()} with model: {model}[Trace: {trace_id}] ".center(80, "*"),
    )
    for name, value in request_details.items():
        logger.info("  %s: %s", name, value)
    if schema is None:
        logger.info("  Parameter categories unavailable: plugin schema is not registered.")
        definitions: Mapping[str, JSONValue] = {}
        categories: Mapping[str, JSONValue] = {}
    else:
        definitions, categories = schema
    _log_parameter_section(
        logger, "Startup Parameters (Snapshotted)", startup, definitions, categories
    )
    logger.info("  %s", "=" * 76)
    _log_parameter_section(
        logger, "Inference Parameters (Live)", inference, definitions, categories
    )
    logger.info("*" * 80)
