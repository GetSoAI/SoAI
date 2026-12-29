"""SoAI - Durable orchestrator queue SQL task predicates [backend/database/repositories/tasks/orchestrator_queue_task_predicates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.tasks.status_policy import active_task_status_placeholders

__all__ = ("active_task_exists_clause", "ready_plugin_clauses")


def active_task_exists_clause() -> str:
    return f"""
                   AND EXISTS (
                       SELECT 1
                         FROM unified_tasks AS ut
                        WHERE ut.task_id = orchestrator_queue_items.task_id
                          AND ut.status IN ({active_task_status_placeholders()})
                   )
    """


def ready_plugin_clauses(plugins: tuple[str, ...], unrepresented_only: bool) -> tuple[str, str]:
    order = "plugin_name IS NULL," if unrepresented_only else ""
    if not plugins:
        return "", order
    placeholders = ", ".join("?" for _ in plugins)
    if unrepresented_only:
        return f"AND (plugin_name IS NULL OR plugin_name NOT IN ({placeholders}))", order
    return "", f"CASE WHEN plugin_name IN ({placeholders}) THEN 1 ELSE 0 END,"
