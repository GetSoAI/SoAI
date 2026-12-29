/* SoAI - Plugin setup navigation contract [frontend/assets/ts/core/plugins/setupRoutes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requirePortablePluginIdentifier } from '@core/plugins/portablePluginIdentifier.ts';

type PluginSetupAction = 'backend' | 'enable';

const resolvePluginSetupAction = (modal: string | null): PluginSetupAction | null => {
    if (modal === 'backend' || modal === 'speech-backend') return 'backend';
    if (modal === 'enable' || modal === 'speech-enable') return 'enable';
    return null;
};

const buildPluginSetupRoute = (action: PluginSetupAction, plugin: string): string => `#plugins?${new URLSearchParams({ modal: action, plugin: requirePortablePluginIdentifier(plugin) }).toString()}`;

export { buildPluginSetupRoute, resolvePluginSetupAction };
export type { PluginSetupAction };
