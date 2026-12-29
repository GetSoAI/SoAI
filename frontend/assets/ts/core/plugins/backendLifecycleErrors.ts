/* SoAI - Backend lifecycle failure messages [frontend/assets/ts/core/plugins/backendLifecycleErrors.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';

const resolveBackendLifecycleError = (code: string | null): string | null => {
    switch (code) {
        case 'backend_removal_restart_required':
            return i18n.t('plugins.errors.backendRemovalRestartRequired');
        case 'backend_guest_cleanup_failed':
            return i18n.t('plugins.errors.backendGuestCleanupFailed');
        case 'backend_docker_cli_missing':
            return i18n.t('plugins.errors.backendDockerCliMissing');
        case 'plugin_lifecycle_locked':
            return i18n.t('plugins.errors.backendLifecycleLocked');
        case 'backend_docker_engine_unavailable':
            return i18n.t('plugins.errors.backendDockerEngineUnavailable');
        case 'backend_docker_nvidia_gpu_unavailable':
            return i18n.t('plugins.errors.backendDockerNvidiaGpuUnavailable');
        case 'backend_docker_buildx_unavailable':
            return i18n.t('plugins.errors.backendDockerBuildxUnavailable');
        case 'backend_docker_builder_unavailable':
            return i18n.t('plugins.errors.backendDockerBuilderUnavailable');
        case 'backend_docker_storage_unavailable':
            return i18n.t('plugins.errors.backendDockerStorageUnavailable');
        case 'backend_docker_storage_unmapped':
            return i18n.t('plugins.errors.backendDockerStorageUnmapped');
        case 'backend_docker_storage_access_denied':
            return i18n.t('plugins.errors.backendDockerStorageAccessDenied');
        case 'backend_docker_storage_changed':
            return i18n.t('plugins.errors.backendDockerStorageChanged');
        case 'ipc_cancellation_cleanup_failed':
            return i18n.t('plugins.errors.backendCancellationCleanupFailed');
        case 'melotts_container_cleanup_failed':
            return i18n.t('plugins.errors.melottsContainerCleanupFailed');
        case 'model_conversion_failed':
            return i18n.t('plugins.errors.modelConversionFailed');
        case 'model_conversion_dependency_missing':
            return i18n.t('plugins.errors.modelConversionDependencyMissing');
        default:
            return null;
    }
};

const resolveBackendInstallationError = (code: string | null): string | null => (code === 'external_service_error' ? i18n.t('plugins.errors.backendDownloadServiceUnavailable') : null);

export { resolveBackendInstallationError, resolveBackendLifecycleError };
