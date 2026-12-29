/* SoAI - Logs page contracts constants [frontend/assets/ts/pages/logs/contracts/constants.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LogLevelFilter } from '@core/logvalidation/severity.ts';
import { i18n } from '@core/i18n/index.ts';

const DEFAULT_LOG_LINE_LIMIT = 250;
const DEFAULT_TEXT_ZOOM = 1;

export { DEFAULT_LOG_LINE_LIMIT, DEFAULT_TEXT_ZOOM };

const getLogLevelLabel = (level: LogLevelFilter): string => {
    switch (level) {
        case 'DEFAULT':
            return i18n.t('logs.logLevel.options.DEFAULT');
        case 'TRACE':
            return i18n.t('logs.logLevel.options.TRACE');
        case 'DEBUG':
            return i18n.t('logs.logLevel.options.DEBUG');
        case 'INFO':
            return i18n.t('logs.logLevel.options.INFO');
        case 'WARNING':
            return i18n.t('logs.logLevel.options.WARNING');
        case 'ERROR':
            return i18n.t('logs.logLevel.options.ERROR');
        case 'CRITICAL':
            return i18n.t('logs.logLevel.options.CRITICAL');
    }
};

export { getLogLevelLabel };
