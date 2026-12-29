/* SoAI - MCP OAuth settings state [frontend/assets/ts/features/settings/mcp/mcpOauthState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { isSettingsOauthStatus } from '@features/settings/oauthValues.ts';
import { resolveSettingsOauthFailureMessage, resolveSettingsOauthStatusLabel, type SettingsOauthStatusLabelCatalog } from '@features/settings/oauthStatusPresentation.ts';

const getMcpOauthStatusLabels = (): SettingsOauthStatusLabelCatalog => ({
    ready: i18n.t('settings.mcp.servers.oauthStatus.ready'),
    none: i18n.t('settings.mcp.servers.oauthStatus.none'),
    authRequired: i18n.t('settings.mcp.servers.oauthStatus.auth_required'),
    insufficientScope: i18n.t('settings.mcp.servers.oauthStatus.insufficient_scope'),
    expired: i18n.t('settings.mcp.servers.oauthStatus.expired'),
    error: i18n.t('settings.mcp.servers.oauthStatus.error')
});

const resolveMcpOauthStatusLabel = (oauthStatus: string | null): string => {
    if (!isSettingsOauthStatus(oauthStatus)) {
        return i18n.t('settings.mcp.servers.oauthStatus.none');
    }
    return resolveSettingsOauthStatusLabel(oauthStatus, getMcpOauthStatusLabels()) ?? i18n.t('settings.mcp.servers.oauthStatus.none');
};

const resolveMcpOauthFailureMessage = (oauthStatus: string | null | undefined): string => {
    const normalizedStatus = isSettingsOauthStatus(oauthStatus) ? oauthStatus : null;
    return resolveSettingsOauthFailureMessage(i18n.t('settings.mcp.notifications.oauthFailed'), normalizedStatus, getMcpOauthStatusLabels());
};

export { resolveMcpOauthFailureMessage, resolveMcpOauthStatusLabel };
