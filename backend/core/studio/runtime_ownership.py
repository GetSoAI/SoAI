"""SoAI - Studio task worker ownership [backend/core/studio/runtime_ownership.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.validation.strict_numbers import require_positive_int_strict

if TYPE_CHECKING:
    from core.plugins.protocols_instance import ModelContextProtocol
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict

__all__ = ("ImageRuntimeOwnership",)


@dataclass(frozen=True, slots=True)
class ImageRuntimeOwnership:
    worker_generation: int
    stop: Callable[[Exception], Awaitable[None]]
    native_stopped: asyncio.Event
    validate_request_size: Callable[[JSONDict, RequestContext, ModelContextProtocol], None]
    confirm_retained: Callable[[], Awaitable[bool]]

    def __post_init__(self) -> None:
        require_positive_int_strict(
            self.worker_generation, error_message="Image runtime worker generation is invalid."
        )
        require_dependencies(
            owner="ImageRuntimeOwnership",
            stop=self.stop,
            native_stopped=self.native_stopped,
            validate_request_size=self.validate_request_size,
            confirm_retained=self.confirm_retained,
        )
