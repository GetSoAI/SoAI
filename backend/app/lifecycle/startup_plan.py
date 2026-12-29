"""SoAI - Central startup lifecycle plan construction [backend/app/lifecycle/startup_plan.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from app.lifecycle.entries import LifecycleEntry
from app.lifecycle.startup_entries import startup_entry, timed_startup_entry
from core.errors.exceptions import ValidationError
from core.hardware.gpu_control_types import GPUControlStartupResult, GPURecoveryAdmissionState
from core.logging.trace import get_logger
from plugins.clone.clone_committed_integrity import verify_committed_clone_transactions

if TYPE_CHECKING:
    from app.startup_steps.dependencies import StartupStepDependencies
    from app.types_application import ApplicationContext
    from core.mcp.protocols_main import MCPServicesCoordinatorProtocol
    from core.orchestrator.protocols_lifecycle import OrchestratorControlProtocol
    from core.plugins.protocols import PluginManagerProtocol
    from core.state.protocols import StateAggregatorProtocol
    from orchestrator.director import InactivityMonitor

__all__ = (
    "build_background_startup_entries",
    "build_core_actor_startup_entries",
)

LOGGER_NAME = "SoAI.app.lifecycle.startup_plan"


def build_background_startup_entries(
    *,
    application_context: ApplicationContext,
    deps: StartupStepDependencies,
    state_aggregator: StateAggregatorProtocol,
    plugin_manager_instance: PluginManagerProtocol,
) -> tuple[LifecycleEntry, ...]:
    infrastructure_services = application_context.services.infrastructure

    async def verify_committed_clones() -> None:
        count = await verify_committed_clone_transactions(
            application_context.services.databases.plugins
        )
        if count:
            get_logger(LOGGER_NAME).debug(
                "Reviewed %d committed plugin clone transactions before state bootstrap.", count
            )

    entries: list[LifecycleEntry] = [
        timed_startup_entry(
            component_name="API Key Quota Reconciler",
            metric_key="startup.background.api_key_quota_reconciler_start_ms",
            deps=deps,
            action=infrastructure_services.api_key_quota_reservation_reconciler.start,
        ),
        timed_startup_entry(
            component_name="WebUI Attachment Sweeper",
            metric_key="startup.background.webui_attachment_sweeper_start_ms",
            deps=deps,
            action=partial(
                infrastructure_services.webui_attachment_sweeper.start,
                private_storage=application_context.services.storage.private_storage,
                cancel_attachment_parse=application_context.api_runtime_singletons.attachment_parse_tasks.cancel_and_wait,
            ),
        ),
        timed_startup_entry(
            component_name="Conversation PDF Export Sweeper",
            metric_key="startup.background.conversation_pdf_export_sweeper_start_ms",
            deps=deps,
            action=infrastructure_services.conversation_pdf_export_sweeper.start,
        ),
        timed_startup_entry(
            component_name="Database Receipt Sweeper",
            metric_key="startup.background.database_receipt_sweeper_start_ms",
            deps=deps,
            action=infrastructure_services.database_receipt_sweeper.start,
        ),
        timed_startup_entry(
            component_name="Automation Service",
            metric_key="startup.background.automation_service_start_ms",
            deps=deps,
            action=infrastructure_services.automation_service.start,
        ),
        timed_startup_entry(
            component_name="Conversation Input Dispatcher",
            metric_key="startup.background.conversation_input_dispatcher_start_ms",
            deps=deps,
            action=infrastructure_services.conversation_input_dispatcher.start,
        ),
    ]
    entries.append(
        timed_startup_entry(
            component_name="Domain Event Outbox Dispatcher",
            metric_key="startup.background.domain_event_outbox_start_ms",
            deps=deps,
            action=infrastructure_services.domain_event_outbox_dispatcher.start,
        ),
    )
    messaging_gateway = infrastructure_services.messaging_gateway
    if messaging_gateway is not None:
        entries.append(
            timed_startup_entry(
                component_name="Messaging Gateway",
                metric_key="startup.background.messaging_gateway_start_ms",
                deps=deps,
                action=messaging_gateway.start,
            ),
        )
    entries.extend(
        (
            timed_startup_entry(
                component_name="Plugin Circuit Breaker Notifications",
                metric_key="startup.background.plugin_circuit_breaker_notifications_start_ms",
                deps=deps,
                action=infrastructure_services.plugin_circuit_breaker_notifications.start,
            ),
            timed_startup_entry(
                component_name="Runtime Incident Notifications",
                metric_key="startup.background.runtime_incident_notifications_start_ms",
                deps=deps,
                action=infrastructure_services.runtime_incident_notifications.start,
                critical=False,
            ),
            timed_startup_entry(
                component_name="Communications Sync Actor",
                metric_key="startup.background.communications_sync_start_ms",
                deps=deps,
                action=infrastructure_services.communications.sync_actor.start,
            ),
        )
    )
    entries.extend(
        (
            timed_startup_entry(
                component_name="Committed Plugin Clone Integrity",
                metric_key="startup.background.committed_clone_integrity_ms",
                deps=deps,
                action=verify_committed_clones,
            ),
            timed_startup_entry(
                component_name="State Aggregator",
                metric_key="startup.background.state_aggregator_start_ms",
                deps=deps,
                action=state_aggregator.start,
            ),
            timed_startup_entry(
                component_name="Authoritative Plugin State Dispatcher",
                metric_key="startup.background.authoritative_plugin_dispatcher_start_ms",
                deps=deps,
                action=infrastructure_services.authoritative_plugin_state_dispatcher.start,
            ),
            timed_startup_entry(
                component_name="Plugin Manager",
                metric_key="startup.background.plugin_manager_initialize_ms",
                deps=deps,
                action=plugin_manager_instance.initialize,
            ),
        ),
    )
    entries.append(
        timed_startup_entry(
            component_name="Mutation Command Supervisor",
            metric_key="startup.background.mutation_command_supervisor_start_ms",
            deps=deps,
            action=infrastructure_services.mutation_command_supervisor.start,
        ),
    )
    entries.append(
        timed_startup_entry(
            component_name="Backend Update Reconciliation",
            metric_key="startup.background.backend_update_reconciliation_start_ms",
            deps=deps,
            action=application_context.services.plugins.backend_update_reconciliation.start,
            critical=False,
        )
    )
    entries.append(
        timed_startup_entry(
            component_name="Maintenance Notifications",
            metric_key="startup.background.maintenance_notifications_start_ms",
            deps=deps,
            action=application_context.services.plugins.maintenance_notifications.start,
            critical=False,
        )
    )
    return tuple(entries)


def build_core_actor_startup_entries(
    *,
    application_context: ApplicationContext,
    inactivity_monitor_instance: InactivityMonitor,
    orchestrator_control_instance: OrchestratorControlProtocol,
    model_context_protocol_coordinator: MCPServicesCoordinatorProtocol,
    hardware_activation_enabled: bool,
    setup_required: bool,
) -> tuple[LifecycleEntry, ...]:
    infrastructure_services = application_context.services.infrastructure
    entries: list[LifecycleEntry] = [
        startup_entry(
            component_name="Orchestrator",
            action=orchestrator_control_instance.start,
        ),
        startup_entry(
            component_name="Inactivity Monitor",
            action=inactivity_monitor_instance.start,
        ),
        startup_entry(
            component_name="SoAI Bench",
            action=infrastructure_services.hardware.soaibench.reconcile_startup,
        ),
    ]
    if hardware_activation_enabled and not setup_required:

        async def _start_hardware_monitoring() -> None:
            await infrastructure_services.hardware.manager.start_monitoring()

        async def _start_gpu_tuning() -> None:
            result = await infrastructure_services.hardware.gpu_tuning.apply_startup_gpu_settings()
            if not isinstance(result, GPUControlStartupResult):
                raise ValidationError("GPU startup did not return its actual typed readiness.")
            if (
                result.admission is not None
                and result.admission.state != GPURecoveryAdmissionState.CLEAR
            ):
                application_context.logging.logger.warning(
                    "GPU startup admission remains %s (operation %s).",
                    result.admission.state.value,
                    result.admission.operation_id,
                )

        entries.extend(
            (
                startup_entry(
                    component_name="Hardware Manager",
                    action=_start_hardware_monitoring,
                ),
                startup_entry(
                    component_name="Hardware GPU Tuning",
                    action=_start_gpu_tuning,
                    critical=False,
                ),
            ),
        )
    entries.append(
        startup_entry(
            component_name="MCP Services Coordinator",
            action=model_context_protocol_coordinator.start,
        ),
    )
    return tuple(entries)
