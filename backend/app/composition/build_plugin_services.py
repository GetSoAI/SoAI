"""SoAI - Plugin service and update supervision composition [backend/app/composition/build_plugin_services.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from app.background.maintenance_notifications import (
    MaintenanceNotificationService,
    MaintenanceNotificationServiceDependencies,
)
from app.types_services_runtime import PluginServices
from plugins.manager.backend_update_reconciliation import (
    BackendUpdateReconciliation,
    BackendUpdateReconciliationDependencies,
)

if TYPE_CHECKING:
    from app.composition.manager_preconditions import ManagerPreconditions
    from core.config.protocols import ConfigProtocol
    from core.runtime.protocols import RuntimeFlagsViewProtocol, RuntimeStateStoreProtocol
    from core.webui_manager.protocols import WebUIManagerProtocol
    from plugins.manager.manager import PluginManager

__all__ = ("build_plugin_services",)


def build_plugin_services(
    *,
    config: ConfigProtocol,
    runtime_state: RuntimeStateStoreProtocol,
    runtime_flags: RuntimeFlagsViewProtocol,
    preconditions: ManagerPreconditions,
    plugin_manager: PluginManager,
    webui_manager: WebUIManagerProtocol,
) -> PluginServices:
    return PluginServices(
        plugin_manager=plugin_manager,
        backend_update_reconciliation=BackendUpdateReconciliation(
            BackendUpdateReconciliationDependencies(
                manager=plugin_manager,
                runtime=runtime_state,
                notifications=preconditions.database_notifications,
            )
        ),
        maintenance_notifications=MaintenanceNotificationService(
            MaintenanceNotificationServiceDependencies(
                config=config,
                runtime_state=runtime_state,
                runtime_flags=runtime_flags,
                database_notifications=preconditions.database_notifications,
                database_plugins=preconditions.database_plugins,
                check_for_app_update=plugin_manager.updater.check_for_app_update,
                cancellation_binder=preconditions.cancellation_binder,
                finalizer_tracker=preconditions.finalizer_tracker,
            )
        ),
        webui_manager=webui_manager,
    )
