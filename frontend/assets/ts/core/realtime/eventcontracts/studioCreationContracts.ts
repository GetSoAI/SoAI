/* SoAI - Owner-scoped Studio job invalidation events [frontend/assets/ts/core/realtime/eventcontracts/studioCreationContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_BATCH_LIMIT } from '@core/api/contracts/studioDeletionContracts.ts';
import { defineWebSocketEventContract } from '@core/realtime/eventcontracts/contracts.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredPositiveIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredNonEmptyStringValue } from '@core/types/payloadValueReaders.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { WEBSOCKET_EVENT_TYPES } from '@core/websocketEvents.ts';

type StudioCreationsChange = { userId: number; eventId: string; taskIds: readonly string[] };

const STUDIO_INVALIDATION_LIMIT = STUDIO_BATCH_LIMIT * 4;

const decodeStudioCreationsChange = (payload: JsonValue): StudioCreationsChange => {
    const record = requireRecord(payload, 'Studio jobs event');
    const values = record['task_ids'];
    if (!Array.isArray(values) || values.length === 0 || values.length > STUDIO_INVALIDATION_LIMIT) throw new TypeError('Studio jobs event identities are invalid.');
    return {
        userId: readRequiredPositiveIntegerValue(record['user_id'], 'Studio jobs owner'),
        eventId: readRequiredNonEmptyStringValue(record['event_id'], 'Studio jobs event identity'),
        taskIds: values.map((value) => readRequiredNonEmptyStringValue(value, 'Studio job identity'))
    };
};

const STUDIO_CREATION_EVENT_CONTRACTS = Object.freeze({
    creationsChanged: defineWebSocketEventContract(WEBSOCKET_EVENT_TYPES.STUDIO_CREATIONS_CHANGED, decodeStudioCreationsChange)
});

export { STUDIO_CREATION_EVENT_CONTRACTS };
export type { StudioCreationsChange };
