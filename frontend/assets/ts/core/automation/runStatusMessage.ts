/* SoAI - Automation run status message presentation [frontend/assets/ts/core/automation/runStatusMessage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';

const resolveAutomationRunStatusMessage = (statusMessage: string): string => {
    if (statusMessage.startsWith('timeout:')) {
        return i18n.t('automation.runStatusMessage.timeLimit');
    }
    switch (statusMessage) {
        case 'server shutting down':
        case 'backend restarted':
            return i18n.t('automation.runStatusMessage.restarted');
        case 'stale (no live worker)':
            return i18n.t('automation.runStatusMessage.interrupted');
        case 'User requested cancellation via WebUI.':
        case 'Automation run deletion requested.':
            return i18n.t('automation.runStatusMessage.stopped');
        case 'overlap':
            return i18n.t('automation.runStatusMessage.overlap');
        case 'disabled':
            return i18n.t('automation.runStatusMessage.disabled');
        default:
            return statusMessage;
    }
};

export { resolveAutomationRunStatusMessage };
