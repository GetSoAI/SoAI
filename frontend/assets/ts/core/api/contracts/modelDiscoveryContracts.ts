/* SoAI - Model discovery realtime contracts [frontend/assets/ts/core/api/contracts/modelDiscoveryContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isArray } from '@core/typeGuards.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { readRequiredStringArrayValue } from '@core/types/payloadArrayReaders.ts';
import { readRequiredNonNegativeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readNullableTrimmedStringValue, readRequiredBooleanValue, readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';

type ModelDiscoveryStatus = 'inspecting' | 'ready' | 'rejected' | 'cancelled' | 'cleanup_pending';

interface ModelDiscoveryCandidate {
    id: string;
    artifactId: string;
    plugin: string;
    name: string;
    status: ModelDiscoveryStatus;
    reason: string | null;
    modelIds: string[];
}

interface ModelDiscoverySnapshot {
    instanceId: string;
    generation: number;
    revision: number;
    running: boolean;
    updatedAtMs: number;
    candidates: ModelDiscoveryCandidate[];
}

const decodeModelDiscoverySnapshot = (value: JsonValue): ModelDiscoverySnapshot => {
    const record = requireRecord(value, 'Model discovery snapshot');
    const entries = record['candidates'];
    if (!isArray(entries)) throw new TypeError('Model discovery candidates must be an array');
    const seen = new Set<string>();
    const candidates = entries.map((entry): ModelDiscoveryCandidate => {
        const candidate = requireRecord(entry, 'Model discovery candidate');
        const id = readRequiredTrimmedStringValue(candidate['id'], 'Discovery candidate id');
        const status = candidate['status'];
        if (status !== 'inspecting' && status !== 'ready' && status !== 'rejected' && status !== 'cancelled' && status !== 'cleanup_pending') throw new TypeError('Invalid model discovery status');
        if (seen.has(id)) throw new TypeError('Duplicate model discovery candidate');
        seen.add(id);
        const modelIds = readRequiredStringArrayValue(candidate['model_ids'], 'Discovery model identities');
        if (modelIds.some((modelId) => !modelId.trim()) || new Set(modelIds).size !== modelIds.length) throw new TypeError('Invalid discovery model identities');
        return {
            id,
            artifactId: readRequiredTrimmedStringValue(candidate['artifact_id'], 'Discovery artifact identity'),
            plugin: readRequiredTrimmedStringValue(candidate['plugin'], 'Discovery plugin'),
            name: readRequiredTrimmedStringValue(candidate['name'], 'Discovery model name'),
            status,
            reason: readNullableTrimmedStringValue(candidate['reason'], 'Discovery reason'),
            modelIds
        };
    });
    return {
        instanceId: readRequiredTrimmedStringValue(record['instance_id'], 'Discovery instance'),
        revision: readRequiredNonNegativeIntegerValue(record['revision'], 'Discovery revision'),
        generation: readRequiredNonNegativeIntegerValue(record['generation'], 'Discovery generation'),
        running: readRequiredBooleanValue(record['running'], 'Discovery running'),
        updatedAtMs: readRequiredNonNegativeIntegerValue(record['updated_at_ms'], 'Discovery timestamp'),
        candidates
    };
};

export { decodeModelDiscoverySnapshot };
export type { ModelDiscoveryCandidate, ModelDiscoverySnapshot, ModelDiscoveryStatus };
