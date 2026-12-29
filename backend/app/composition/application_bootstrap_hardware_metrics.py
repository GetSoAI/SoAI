"""SoAI - Bootstrap stage hardware and metrics composition [backend/app/composition/application_bootstrap_hardware_metrics.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from app.application_dependencies import ApplicationEnvironment
from app.composition.build_cancellation_system import CancellationSystem
from app.composition.build_hardware import build_hardware_services
from app.composition.build_metrics import build_metrics_and_state_services
from app.composition.build_runtime import RuntimeFoundation
from app.composition.service_preconditions import require_initialized
from app.config.service import ConfigManager
from app.internal_protocols import MetricsAwareEventBusProtocol
from app.types_services_database import DatabaseServices
from core.concurrency.bounded_blocking import create_bounded_thread_pool
from core.config.runtime_config import Config
from core.hardware.protocols import (
    HardwareGpuTuningProtocol,
    HardwareManagerProtocol,
)
from core.hardware.protocols_storage import StorageManagerProtocol
from core.hardware.speed_test.disk_service import DiskSpeedTestService
from core.hardware.speed_test.network_service import NetworkSpeedTestService
from core.logging.trace import get_logger
from core.metrics.protocols import MetricsManagerProtocol
from core.openai.token_counter import PromptTokenCounter
from core.plugins.protocols_instance import FilesProtocol
from core.plugins.runtime_services import PluginPathResolver
from core.runtime.flags_service import RuntimeFlagsService
from core.runtime.state_store import RuntimeStateStore
from core.state.protocols import StateAggregatorProtocol
from core.system.protocols import CommandExecutorProtocol
from core.terminal.protocols import TerminalServiceProtocol
from hardware.activity_registry import HardwareActivityRegistry
from hardware.monitoring.storage_headroom_observer import StorageHeadroomObserver

__all__ = (
    "HardwareAndMetricsServices",
    "build_hardware_and_metrics_services",
)

LOGGER_STORAGE_HEADROOM = "SoAI.hardware.storage.headroom"


@dataclass(frozen=True, slots=True)
class HardwareAndMetricsServices:
    terminal: TerminalServiceProtocol
    hardware_gpu_tuning: HardwareGpuTuningProtocol
    hardware_manager: HardwareManagerProtocol
    command_executor: CommandExecutorProtocol | None
    hardware_activity_registry: HardwareActivityRegistry
    metrics_manager: MetricsManagerProtocol
    state_aggregator: StateAggregatorProtocol
    storage_manager: StorageManagerProtocol
    prompt_token_counter: PromptTokenCounter


def build_hardware_and_metrics_services(
    *,
    environment: ApplicationEnvironment,
    runtime_state: RuntimeStateStore,
    config: Config,
    config_manager: ConfigManager,
    files: FilesProtocol,
    runtime_flags_service: RuntimeFlagsService,
    event_bus: MetricsAwareEventBusProtocol,
    database_services: DatabaseServices,
    cancellation_system: CancellationSystem,
    runtime_foundation: RuntimeFoundation,
    disk_speed_test_service: DiskSpeedTestService,
    network_speed_test_service: NetworkSpeedTestService,
) -> HardwareAndMetricsServices:
    (
        metrics_manager,
        state_aggregator,
        storage_manager,
        prompt_token_counter,
    ) = build_metrics_and_state_services(
        config=config,
        files=files,
        base_dir=environment.base_dir,
        event_bus=event_bus,
        database_writer=require_initialized(
            database_services.core,
            message="Database core is required but was not initialized.",
        ).writer,
        database_metrics=require_initialized(
            database_services.metrics,
            message="Database metrics is required but was not initialized.",
        ),
        database_hardware=require_initialized(
            database_services.hardware,
            message="Database hardware is required but was not initialized.",
        ),
        database_plugins=require_initialized(
            database_services.plugins,
            message="Database plugins is required but was not initialized.",
        ),
        cancellation_binder=cancellation_system.binder,
        finalizer_tracker=cancellation_system.finalizer_tracker,
        lifecycle_coordinator=runtime_foundation.lifecycle_coordinator,
    )

    def resolve_model_paths() -> tuple[str, ...]:
        paths: set[str] = set()
        for plugin_name, plugin_configuration in config_manager.configs.items():
            if plugin_name == "core":
                continue
            override = plugin_configuration.get("MODELS_PATH_OVERRIDE")
            if isinstance(override, str) and override.strip():
                paths.add(
                    PluginPathResolver(
                        plugin_name, config, files, {"MODELS_PATH_OVERRIDE": override}
                    ).models_directory()
                )
        return tuple(sorted(paths))

    (
        terminal,
        hardware_gpu_tuning,
        hardware_manager,
        command_executor,
        hardware_activity_registry,
    ) = build_hardware_services(
        hardware_available=runtime_state.hardware_manager_available,
        database_notifications=database_services.notifications,
        storage_headroom_observer=StorageHeadroomObserver(
            inspect_headroom=storage_manager.inspect_managed_disk_headroom,
            resolve_model_paths=resolve_model_paths,
            is_current_inspection=storage_manager.is_current_managed_disk_headroom,
            pool_factory=lambda: create_bounded_thread_pool(
                label="storage-headroom",
                thread_name_prefix="soai-headroom",
                max_workers=1,
                max_in_flight=1,
            ),
            notifications=require_initialized(
                database_services.notifications,
                message="Database notifications are required for storage monitoring.",
            ),
            event_bus=event_bus,
            logger=get_logger(LOGGER_STORAGE_HEADROOM),
            cancellation_binder=cancellation_system.binder,
            finalizer_tracker=cancellation_system.finalizer_tracker,
        ),
        config=config,
        base_dir=environment.base_dir,
        event_bus=event_bus,
        database_hardware=require_initialized(
            database_services.hardware,
            message="Database hardware is required but was not initialized.",
        ),
        cancellation_binder=cancellation_system.binder,
        finalizer_tracker=cancellation_system.finalizer_tracker,
        lifecycle_coordinator=runtime_foundation.lifecycle_coordinator,
        runtime_flags=runtime_flags_service,
        disk_speed_test_service=disk_speed_test_service,
        network_speed_test_service=network_speed_test_service,
    )
    return HardwareAndMetricsServices(
        terminal=terminal,
        hardware_gpu_tuning=hardware_gpu_tuning,
        hardware_manager=hardware_manager,
        command_executor=command_executor,
        hardware_activity_registry=hardware_activity_registry,
        metrics_manager=metrics_manager,
        state_aggregator=state_aggregator,
        storage_manager=storage_manager,
        prompt_token_counter=prompt_token_counter,
    )
