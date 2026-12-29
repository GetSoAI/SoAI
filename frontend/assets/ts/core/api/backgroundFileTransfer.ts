/* SoAI - Document-owned file transfer lifetime [frontend/assets/ts/core/api/backgroundFileTransfer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { registerBeforeUnloadPrompt } from '@core/navigationGuards.ts';

const runBackgroundFileTransfer = async <T>(transfer: () => Promise<T>): Promise<T> => {
    const release = registerBeforeUnloadPrompt({ hasUnsavedChanges: () => true, getMessage: () => i18n.t('settings.unsavedChanges') });
    try {
        return await transfer();
    } finally {
        release();
    }
};

export { runBackgroundFileTransfer };
