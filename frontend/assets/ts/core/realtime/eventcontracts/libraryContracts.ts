/* SoAI - Owner-scoped library invalidation events [frontend/assets/ts/core/realtime/eventcontracts/libraryContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { defineWebSocketEventContract, type WebSocketEventContract } from '@core/realtime/eventcontracts/contracts.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredPositiveIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredNonEmptyStringValue } from '@core/types/payloadValueReaders.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { WEBSOCKET_EVENT_TYPES } from '@core/websocketEvents.ts';

type LibraryChange = { userId: number; eventId: string };

const decodeLibraryChange = (payload: JsonValue): LibraryChange => {
    const record = requireRecord(payload, 'Library event');
    return { userId: readRequiredPositiveIntegerValue(record['user_id'], 'Library owner'), eventId: readRequiredNonEmptyStringValue(record['event_id'], 'Library event identity') };
};

const LIBRARY_EVENT_CONTRACTS = Object.freeze({
    peopleChanged: defineWebSocketEventContract(WEBSOCKET_EVENT_TYPES.PEOPLE_CHAT_CHANGED, decodeLibraryChange),
    directoryChanged: defineWebSocketEventContract(WEBSOCKET_EVENT_TYPES.PEOPLE_DIRECTORY_CHANGED, (payload) => {
        const record = requireRecord(payload, 'Directory change');
        if ('user_id' in record || 'thread_id' in record) throw new TypeError('Directory refresh must be anonymous.');
        return { eventId: readRequiredNonEmptyStringValue(record['event_id'], 'Directory event identity') };
    }),
    memoryChanged: defineWebSocketEventContract(WEBSOCKET_EVENT_TYPES.MEMORY_LIBRARY_CHANGED, decodeLibraryChange),
    chatPresetsChanged: defineWebSocketEventContract(WEBSOCKET_EVENT_TYPES.CHAT_PRESET_LIBRARY_CHANGED, decodeLibraryChange),
    studioPresetsChanged: defineWebSocketEventContract(WEBSOCKET_EVENT_TYPES.STUDIO_PRESET_LIBRARY_CHANGED, decodeLibraryChange)
});

const LIBRARY_EVENT_CONTRACT_LIST: readonly Readonly<WebSocketEventContract<{ eventId: string }>>[] = Object.freeze([LIBRARY_EVENT_CONTRACTS.peopleChanged, LIBRARY_EVENT_CONTRACTS.directoryChanged, LIBRARY_EVENT_CONTRACTS.memoryChanged, LIBRARY_EVENT_CONTRACTS.chatPresetsChanged, LIBRARY_EVENT_CONTRACTS.studioPresetsChanged]);

const resolveLibraryEventContract = (eventType: string): Readonly<WebSocketEventContract<{ eventId: string }>> | null => LIBRARY_EVENT_CONTRACT_LIST.find((contract) => contract.eventType === eventType) ?? null;

export { LIBRARY_EVENT_CONTRACTS, resolveLibraryEventContract };
