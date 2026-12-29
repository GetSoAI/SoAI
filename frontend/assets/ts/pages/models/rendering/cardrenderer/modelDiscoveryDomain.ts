/* SoAI - Localized model discovery presentation [frontend/assets/ts/pages/models/rendering/cardrenderer/modelDiscoveryDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { resolveProviderStatusErrorMessage } from '@core/models/providerSetupErrors.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';
import type { ModelDiscoveryItem } from '@pages/models/state/modelDiscoveryState.ts';

const modelDiscoveryLabel = (item: ModelDiscoveryItem, externalProvider: boolean | null): string => {
    if (item.discoveryStatus === 'stale') return i18n.t('models.discovery.progressUnavailable');
    if (item.discoveryStatus === 'cancelled') return i18n.t('models.discovery.cancelled');
    if (item.discoveryStatus === 'cleanup_pending') return i18n.t('models.discovery.cleanupPending');
    if (item.discoveryStatus !== 'rejected') return i18n.t('models.discovery.inspecting');
    if (item.discoveryReason === 'runtime_unavailable' || (item.discoveryReason === 'provider_unavailable' && externalProvider === false)) return i18n.t('models.discovery.runtimeUnavailable');
    switch (item.discoveryReason) {
        case 'permission_denied':
            return i18n.t('models.discovery.permissionDenied');
        case 'invalid_artifact':
            return i18n.t('models.discovery.invalidArtifact');
        case 'catalog_changed':
            return i18n.t('models.discovery.catalogChanged');
        case 'provider_unavailable': {
            const provider = item.catalogModel?.providerMetadata;
            if (isJsonObject(provider)) {
                const errorMessage = resolveProviderStatusErrorMessage(toTrimmedString(provider['status']) || null, provider['lastErrorPayload']);
                if (errorMessage !== null) return errorMessage;
            }
            return i18n.t('models.discovery.providerUnavailable');
        }
        case 'storage_unavailable':
            return i18n.t('hardware.cards.storage.unavailable');
        case 'inspection_incomplete':
            return i18n.t('models.discovery.incomplete');
        default:
            return i18n.t('models.discovery.rejected');
    }
};

const isModelDiscoveryBusy = (item: ModelDiscoveryItem): boolean => item.discoveryStatus === 'inspecting' || item.discoveryStatus === 'ready' || item.discoveryStatus === 'cleanup_pending';

export { modelDiscoveryLabel, isModelDiscoveryBusy };
