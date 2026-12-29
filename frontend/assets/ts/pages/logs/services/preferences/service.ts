/* SoAI - Logs page preferences service [frontend/assets/ts/pages/logs/services/preferences/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getLogValidation } from '@core/logvalidation/public.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import { isFunction, isObject } from '@core/typeGuards.ts';
import { DEFAULT_LOG_LINE_LIMIT } from '@pages/logs/contracts/constants.ts';

const resolveLogLineLimitFromStorage = (storage: StorageService | null | undefined): number => {
    if (!storage || !isObject(storage)) {
        return DEFAULT_LOG_LINE_LIMIT;
    }
    const getLogLineLimit = storage['getLogLineLimit'];
    if (!isFunction(getLogLineLimit)) {
        return DEFAULT_LOG_LINE_LIMIT;
    }
    const lineLimit = getLogLineLimit(DEFAULT_LOG_LINE_LIMIT);
    const limitResult = getLogValidation().validateLogLineLimit(lineLimit);
    return limitResult.valid && limitResult.limit !== null ? limitResult.limit : DEFAULT_LOG_LINE_LIMIT;
};

export { resolveLogLineLimitFromStorage };
