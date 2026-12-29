/* SoAI - Chat token-rate event validation [frontend/assets/ts/core/realtime/eventcontracts/chatStreamTokenRate.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeChatTokenRateSnapshot, type ChatTokenRateSnapshot } from '@core/api/contracts/chatTokenRateContracts.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredTrimmedStringValue, readRequiredEpochMsValue } from '@core/types/payloadValueReaders.ts';
import { readRequiredPositiveIntegerValue, readRequiredNonNegativeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { WEBSOCKET_EVENT_TYPES } from '@core/websocketEvents.ts';

interface ChatStreamTokenRateEnvelope {
    userId: number;
    convId: string;
    requestId: string;
    assistantAtMs: number;
    assistantTurnAtMs: number;
    modelVariantIndex: number;
    tokenRate: ChatTokenRateSnapshot;
}

const decodeChatStreamTokenRate = (value: JsonValue): ChatStreamTokenRateEnvelope => {
    const record = requireRecord(value, 'Chat token-rate event');
    if (record['type'] !== WEBSOCKET_EVENT_TYPES.CHAT_STREAM_TOKEN_RATE) throw new TypeError('Invalid Chat token-rate event type');
    return {
        userId: readRequiredPositiveIntegerValue(record['user_id'], 'Chat token-rate event.user_id'),
        convId: readRequiredTrimmedStringValue(record['conv_id'], 'Chat token-rate event.conv_id'),
        requestId: readRequiredTrimmedStringValue(record['request_id'], 'Chat token-rate event.request_id'),
        assistantAtMs: readRequiredEpochMsValue(record['assistant_at_ms'], 'Chat token-rate event.assistant_at_ms'),
        assistantTurnAtMs: readRequiredEpochMsValue(record['assistant_turn_at_ms'], 'Chat token-rate event.assistant_turn_at_ms'),
        modelVariantIndex: readRequiredNonNegativeIntegerValue(record['model_variant_index'], 'Chat token-rate event.model_variant_index'),
        tokenRate: decodeChatTokenRateSnapshot(record)
    };
};

export { decodeChatStreamTokenRate };
export type { ChatStreamTokenRateEnvelope };
