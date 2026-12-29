"""SoAI - Plugin worker calls settled after parent cancellation [backend/plugins/worker/cancellation_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "BACKEND_LIFECYCLE_WORKER_METHODS",
    "CANCELLATION_SETTLED_WORKER_METHODS",
    "DELETE_MODEL_WORKER_METHOD",
    "DOWNLOAD_MODEL_WORKER_METHOD",
    "DEMAND_BACKEND_WORKER_METHODS",
)

BACKEND_LIFECYCLE_WORKER_METHODS: frozenset[str] = frozenset(
    {
        "call.install_backend",
        "call.update_backend",
        "call.remove_backend",
        "call.cleanup_partial_installation",
    }
)
DELETE_MODEL_WORKER_METHOD = "call.delete_model"
DOWNLOAD_MODEL_WORKER_METHOD = "call.download_model"
DEMAND_BACKEND_WORKER_METHODS: frozenset[str] = frozenset(
    (
        "call.get_status",
        "call.start",
        "call.start_with_model",
        "call.load_model_in_service",
        "call.handle_request",
    )
)
CANCELLATION_SETTLED_WORKER_METHODS: frozenset[str] = frozenset(
    (
        "call.discover_models",
        "call.handle_request",
        "call.count_prompt_tokens",
        DELETE_MODEL_WORKER_METHOD,
        DOWNLOAD_MODEL_WORKER_METHOD,
        *BACKEND_LIFECYCLE_WORKER_METHODS,
    )
)
