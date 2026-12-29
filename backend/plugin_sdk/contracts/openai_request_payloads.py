"""SoAI - Published SDK OpenAI request payload contract [backend/plugin_sdk/contracts/openai_request_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.openai.endpoint_request_contracts import OpenAIRequestBodyOperation
from core.openai.upstream_request_payloads import (
    build_openai_upstream_request_body_payload,
    resolve_openai_upstream_custom_request_field_names,
)

__all__ = (
    "OpenAIRequestBodyOperation",
    "build_openai_upstream_request_body_payload",
    "resolve_openai_upstream_custom_request_field_names",
)
