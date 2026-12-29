/* SoAI - Shared header Logs window command [frontend/assets/ts/core/layout/header/logsWindow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { closeDetachedRuntimeWindowsByPage, openDetachedRuntimeWindow } from '@core/runtimeenv/public.ts';

const openHeaderLogsWindow = (): void => {
    closeDetachedRuntimeWindowsByPage('logs');
    openDetachedRuntimeWindow('logs', { title: i18n.t('logs.windowTitle') });
};

export { openHeaderLogsWindow };
