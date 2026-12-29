/* SoAI - Settings page normal tab rendering [frontend/assets/ts/pages/settings/controllers/page/normalTabRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { NormalTabDefinition } from '@core/settings/contracts.ts';
import type { SettingsPageState } from '@pages/settings/controllers/page/state.ts';

const resolveTabManager = (state: SettingsPageState, definition: NormalTabDefinition) => {
    const managers = {
        preferences: state.preferencesManager,
        theme: state.themeManager,
        users: state.usersManager,
        security: state.securityManager,
        licensing: state.licensingManager,
        connect: state.connectManager,
        acl: state.aclManager,
        apiKeys: state.apiKeysManager,
        mcp: state.mcpManager,
        externalAccounts: state.externalAccountsManager,
        messaging: state.messagingManager,
        backup: state.backupManager,
        system: state.systemManager,
        product: definition.rendererId === 'product' ? state.productManagers.get(definition.id) : null
    };
    const manager = managers[definition.rendererId];
    if (!manager) throw new Error(`Settings manager is not initialized for tab: ${definition.id}`);
    return manager;
};
const renderNormalTabContent = (state: SettingsPageState, definition: NormalTabDefinition): string => {
    const manager = resolveTabManager(state, definition);
    if (definition.rendererId === 'preferences') {
        return manager.render(state.instanceIdentityManager?.render().html ?? '', state.speechModelSettingsManager?.render().html ?? '').html;
    }
    return manager.render().html;
};

export { resolveTabManager, renderNormalTabContent };
