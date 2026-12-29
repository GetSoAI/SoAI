/* SoAI - Chat feature collapsed override records [frontend/assets/ts/features/chat/assistanteventtimeline/collapsedOverrideRecords.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import { isArray, isBoolean, isObject } from '@core/typeGuards.ts';

const cloneCollapsedOverrideRecord = (value: JsonValue | null | undefined): Record<string, boolean> | null => {
    if (!isObject(value) || isArray(value)) {
        return null;
    }
    const clone: Record<string, boolean> = {};
    for (const [rawCallId, rawCollapsed] of Object.entries(value)) {
        const callId = rawCallId.trim();
        if (!callId || !isBoolean(rawCollapsed)) {
            continue;
        }
        clone[callId] = rawCollapsed;
    }
    return Object.keys(clone).length > 0 ? clone : null;
};

export { cloneCollapsedOverrideRecord };
