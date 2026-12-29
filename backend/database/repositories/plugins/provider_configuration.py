"""SoAI - Stored provider configuration identity [backend/database/repositories/plugins/provider_configuration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.serialization.json import serialize_json_compact_stable_strict

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = ("provider_configuration_fingerprint",)

_CONFIGURATION_FIELDS = (
    "id",
    "plugin_name",
    "name",
    "api_url",
    "api_key",
    "models_filter",
    "context_window_tokens",
    "extra_headers",
    "extra_query_params",
    "created_at_ms",
)


def provider_configuration_fingerprint(configuration: Mapping[str, JSONValue]) -> str:
    fields: JSONDict = {name: configuration.get(name) for name in _CONFIGURATION_FIELDS}
    return hashlib.sha256(serialize_json_compact_stable_strict(fields).encode("utf-8")).hexdigest()
