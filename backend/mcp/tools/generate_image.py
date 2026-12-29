"""SoAI - MCP utility tool handler: generate_image [backend/mcp/tools/generate_image.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import httpx2

from core.files.image_signature import validate_image_signature
from core.files.inline_image_payload import (
    MAX_INLINE_IMAGE_BASE64_CHARS,
    build_inline_image_payload,
)
from mcp.tools.argument_fields import require_allowed_keys
from mcp.tools.configured_http_endpoint import (
    ConfiguredEndpointNetworkTarget,
    resolve_configured_endpoint_network_target,
)
from mcp.tools.error import MCPToolError
from mcp.tools.generate_image_arguments import (
    parse_generate_image_arguments,
    require_image_tool_dimension_alignment,
)
from mcp.tools.generate_image_automatic1111 import generate_with_automatic1111
from mcp.tools.generate_image_comfyui import generate_with_comfyui
from mcp.tools.generate_image_config import (
    GenerateImageSettings,
    resolve_generate_image_settings,
)
from mcp.tools.generate_image_horde import generate_with_horde
from mcp.tools.generate_image_soai import generate_with_soai, uses_soai_image_engine
from mcp.tools.generate_image_types import (
    ImageGenerationDeadline,
    ImageGenerationRequest,
    ImageGenerationResult,
)
from mcp.tools.provider_http import map_provider_http_exception

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("tool_generate_image", "require_image_execute_mode")

_SUPPORTED_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_ALLOWED_ARGUMENT_KEYS = frozenset(
    {"prompt", "negative_prompt", "width", "height", "seed", "steps", "cfg_scale"},
)


def require_image_execute_mode(utility_tools: MCPUtilityToolsProtocol) -> None:
    request_context = utility_tools.active_request_context.get()
    if request_context is None:
        return
    agent_mode = request_context.agent_mode
    if isinstance(agent_mode, str) and agent_mode.strip().lower() == "plan":
        raise MCPToolError(
            -32602,
            "generate_image is not available in plan mode. Switch to execute mode to create images.",
        )


def _build_request(arguments: JSONDict, settings: GenerateImageSettings) -> ImageGenerationRequest:
    parsed = parse_generate_image_arguments(arguments)
    return ImageGenerationRequest(
        prompt=parsed.prompt,
        negative_prompt=(
            parsed.negative_prompt
            if parsed.negative_prompt is not None
            else settings.negative_prompt
        ),
        width=(
            parsed.width
            if parsed.width is not None
            else require_image_tool_dimension_alignment(settings.default_width, field="width")
        ),
        height=(
            parsed.height
            if parsed.height is not None
            else require_image_tool_dimension_alignment(settings.default_height, field="height")
        ),
        steps=settings.default_steps if parsed.steps is None else parsed.steps,
        cfg_scale=settings.default_cfg_scale if parsed.cfg_scale is None else parsed.cfg_scale,
        seed=parsed.seed,
    )


def _validate_image_body(image_bytes: bytes) -> str:
    is_valid, content_type = validate_image_signature(image_bytes[:32])
    if not is_valid or content_type is None:
        raise MCPToolError(-32603, "Image generation provider returned a non-image response.")
    if content_type not in _SUPPORTED_IMAGE_TYPES:
        raise MCPToolError(
            -32603,
            f"Image generation provider returned unsupported content type: {content_type}.",
        )
    return content_type


async def _resolve_network_target(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    engine: str,
    base_url: str,
) -> ConfiguredEndpointNetworkTarget:
    return await resolve_configured_endpoint_network_target(
        config=utility_tools.config,
        runtime_flags=utility_tools.runtime_flags,
        endpoint_base_url=base_url,
        config_key=f"TOOLS.MCP.GENERATE_IMAGE.{engine.upper()}.BASE_URL",
        tool_name="generate_image",
        capability="image generation provider access",
        config_prefix="TOOLS.MCP.GENERATE_IMAGE",
        local_policy_source=f"MCP generate_image {engine} provider",
        network_blocked_message="Image generation provider network policy blocked access.",
    )


async def _generate(
    utility_tools: MCPUtilityToolsProtocol,
    settings: GenerateImageSettings,
    request: ImageGenerationRequest,
    deadline: ImageGenerationDeadline,
) -> ImageGenerationResult:
    http_client = utility_tools.http_client
    if http_client is None:
        raise MCPToolError(-32603, "HTTP client is not available")
    if settings.engine == "automatic1111":
        target = await _resolve_network_target(
            utility_tools,
            engine="automatic1111",
            base_url=settings.automatic1111.base_url,
        )
        return await generate_with_automatic1111(
            http_client=http_client,
            base_url=target.base_url,
            settings=settings.automatic1111,
            request=request,
            deadline=deadline,
            extensions=target.extensions,
        )
    if settings.engine == "comfyui":
        target = await _resolve_network_target(
            utility_tools,
            engine="comfyui",
            base_url=settings.comfyui.base_url,
        )
        return await generate_with_comfyui(
            http_client=http_client,
            base_url=target.base_url,
            settings=settings.comfyui,
            request=request,
            deadline=deadline,
            poll_interval_sec=settings.poll_interval_sec,
            extensions=target.extensions,
        )
    target = await _resolve_network_target(
        utility_tools,
        engine="ai_horde",
        base_url=settings.ai_horde.base_url,
    )
    return await generate_with_horde(
        utility_tools=utility_tools,
        base_url=target.base_url,
        api_key=settings.ai_horde.api_key,
        model=settings.ai_horde.model,
        request=request,
        deadline=deadline,
        poll_interval_sec=settings.poll_interval_sec,
        extensions=target.extensions,
    )


async def tool_generate_image(
    utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
) -> JSONDict:
    if not bool(utility_tools.config.get_bool("TOOLS.MCP.GENERATE_IMAGE.ENABLED")):
        raise MCPToolError(
            -32603,
            "generate_image is disabled by configuration (TOOLS.MCP.GENERATE_IMAGE.ENABLED=false).",
        )
    require_image_execute_mode(utility_tools)
    if uses_soai_image_engine(utility_tools, arguments):
        return await generate_with_soai(utility_tools, arguments)
    if "model" in arguments:
        raise MCPToolError(
            -32602,
            "model selects a SoAI model only. Set engine to soai and choose a catalog model, or omit model to use the configured image provider.",
        )
    require_allowed_keys(arguments, allowed_keys=_ALLOWED_ARGUMENT_KEYS, tool_name="generate_image")
    settings = resolve_generate_image_settings(utility_tools.config)
    request = _build_request(arguments, settings)
    start_monotonic = time.monotonic()
    deadline = ImageGenerationDeadline(start_monotonic + _effective_timeout_sec(settings))
    try:
        result = await _generate(utility_tools, settings, request, deadline)
    except httpx2.ConnectError as exception:
        raise MCPToolError(
            -32603,
            f"The configured image engine {settings.engine} is unreachable. Check that it is running and its endpoint and network access are correct, or set engine to soai for a local model.",
            {"engine": settings.engine},
        ) from exception
    except httpx2.HTTPError as exception:
        raise map_provider_http_exception(
            exception,
            timeout_message=f"The configured image engine {settings.engine} timed out while processing the request.",
            request_failed_message=f"The configured image engine {settings.engine} rejected or failed the request. Check its status and logs.",
        ) from exception
    elapsed_ms = int((time.monotonic() - start_monotonic) * 1000)
    if len(result.image_bytes) > settings.max_image_bytes:
        raise MCPToolError(-32603, "Image generation provider response exceeded size limit.")
    content_type = _validate_image_body(result.image_bytes)
    inline_payload, failure_reason = build_inline_image_payload(
        content_type=content_type,
        image_bytes=result.image_bytes,
        max_base64_chars=MAX_INLINE_IMAGE_BASE64_CHARS,
    )
    if inline_payload is None:
        raise MCPToolError(
            -32603,
            failure_reason or "Image generation payload exceeded size limit.",
        )
    return {
        "provider": result.provider,
        "content_type": content_type,
        "image_base64": str(inline_payload["image_base64"]),
        "size_bytes": len(result.image_bytes),
        "width": result.width,
        "height": result.height,
        **({"seed": int(result.seed)} if result.seed is not None else {}),
        "elapsed_ms": elapsed_ms,
    }


def _effective_timeout_sec(settings: GenerateImageSettings) -> float:
    if settings.engine == "ai_horde":
        return settings.ai_horde.max_generation_wait_sec
    return settings.timeout_sec
