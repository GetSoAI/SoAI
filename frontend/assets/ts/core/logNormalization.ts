/* SoAI - Shared frontend log normalization [frontend/assets/ts/core/logNormalization.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getLogValidation } from '@core/logvalidation/public.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

class LogNormalizer {
    normalizeLogEntry(entry: JsonValue | null | undefined): LogEntry {
        const validation = getLogValidation().validateLogEntry(entry);
        if (!validation.valid || !validation.entry) {
            throw new Error(`Log validation failed: ${validation.errors.join(', ')}`);
        }
        return validation.entry;
    }
}

let logNormalizationInstance: LogNormalizer | null = null;

const getLogNormalization = (): LogNormalizer => {
    if (!logNormalizationInstance) {
        logNormalizationInstance = new LogNormalizer();
    }
    return logNormalizationInstance;
};

export { LogNormalizer, getLogNormalization };

export type { LogEntry };
