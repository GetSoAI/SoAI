/* SoAI - Localized MCP server connection failures [frontend/assets/ts/core/errors/mcpServerErrorPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';

const resolveMcpServerErrorMessage = (code: string | null): string | null => {
    switch (code) {
        case 'auth_required':
            return i18n.t('settings.mcp.errors.authenticationFailed');
        case 'insufficient_scope':
            return i18n.t('settings.mcp.errors.permissionDenied');
        case 'mcp_authorization_unavailable':
            return i18n.t('settings.mcp.errors.authorizationUnavailable');
        case 'mcp_server_command_unavailable':
            return i18n.t('settings.mcp.errors.commandUnavailable');
        case 'mcp_server_connected':
            return i18n.t('settings.mcp.errors.connected');
        case 'mcp_server_incompatible':
            return i18n.t('settings.mcp.errors.incompatible');
        case 'mcp_server_process_ended':
            return i18n.t('settings.mcp.errors.processEnded');
        case 'mcp_server_timeout':
            return i18n.t('settings.mcp.errors.timeout');
        case 'mcp_server_unreachable':
            return i18n.t('settings.mcp.errors.unreachable');
        default:
            return null;
    }
};

export { resolveMcpServerErrorMessage };
