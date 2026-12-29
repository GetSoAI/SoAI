/* SoAI - Ephemeral Chat token-rate contracts [frontend/assets/ts/core/api/contracts/chatTokenRateContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeTokenUsageSnapshot, type TokenUsageSnapshot } from '@core/api/contracts/tokenUsageContracts.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';
import { readRequiredPositiveIntegerValue, readRequiredFiniteNumberValue } from '@core/types/payloadNumberReaders.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

interface ChatTokenRateSnapshot {
    measurementId: string;
    rateRevision: number;
    deliveredRate5s: number;
    usagePreview?: TokenUsageSnapshot;
}

const decodeChatTokenRateSnapshot = (value: JsonValue): ChatTokenRateSnapshot => {
    const record = requireRecord(value, 'Chat token rate');
    const rate = readRequiredFiniteNumberValue(record['delivered_rate_5s'], 'Chat token rate.delivered_rate_5s');
    if (rate < 0) throw new TypeError('Chat token rate must be non-negative');
    const snapshot: ChatTokenRateSnapshot = {
        measurementId: readRequiredTrimmedStringValue(record['measurement_id'], 'Chat token rate.measurement_id'),
        rateRevision: readRequiredPositiveIntegerValue(record['rate_revision'], 'Chat token rate.rate_revision'),
        deliveredRate5s: rate
    };
    const usage = record['usage_preview'];
    if (usage !== undefined && usage !== null) {
        snapshot.usagePreview = decodeTokenUsageSnapshot(usage);
        if (snapshot.usagePreview.previewRevision === null) throw new TypeError('Chat stream usage requires a revision');
    }
    return snapshot;
};

export { decodeChatTokenRateSnapshot };
export type { ChatTokenRateSnapshot };
