/* SoAI - Catalog changes affecting Studio model availability [frontend/assets/ts/pages/studio/services/setupEnvironmentComposition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isPluginInstallUnavailableStatus, PLUGIN_STATUS_DISABLED } from '@core/state/pluginStatus.ts';
import type { CatalogStore } from '@features/catalog/public.ts';

const studioSetupSignature = (store: Pick<CatalogStore, 'getPlugins'>): string => {
    const plugins = store.getPlugins().map((plugin) => {
        const state = plugin.state === PLUGIN_STATUS_DISABLED ? 'disabled' : isPluginInstallUnavailableStatus(plugin.state ?? '') ? 'unavailable' : 'ready';
        return JSON.stringify([plugin.name, state, plugin.backendVersion, plugin.stats?.modelCount]);
    });
    return JSON.stringify(plugins.sort((left, right) => left.localeCompare(right, 'en')));
};

export { studioSetupSignature };
