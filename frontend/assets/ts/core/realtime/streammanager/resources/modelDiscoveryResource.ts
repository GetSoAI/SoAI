/* SoAI - Ordered incremental model discovery resource [frontend/assets/ts/core/realtime/streammanager/resources/modelDiscoveryResource.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeModelDiscoverySnapshot, type ModelDiscoverySnapshot } from '@core/api/contracts/modelDiscoveryContracts.ts';
import { unwrap } from '@core/realtime/streammanager/resources/normalizers.ts';
import { createImmutableResourceCollectionValue, createImmutableResourceValue } from '@core/realtime/streammanager/resources/resourceValue.ts';
import type { ResourceRegistrationConfig } from '@core/realtime/streammanager/types.ts';
import { stableJsonStringify } from '@core/serialization/json.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredBooleanValue } from '@core/types/payloadValueReaders.ts';
import { isJsonArray, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type DiscoveryRevision = Omit<ModelDiscoverySnapshot, 'candidates'>;

class ModelDiscoveryResourceIndex {
    #current: { value: JsonObject; revision: DiscoveryRevision; candidates: Map<string, JsonObject> } | null = null;

    update(previousValue: JsonValue | null, payload: JsonValue | null, updateType: string): JsonObject | null {
        const indexed = this.#current?.value === previousValue ? this.#current : null;
        this.#current = null;
        let candidates = indexed?.candidates ?? new Map<string, JsonObject>();
        let previous = indexed?.revision;
        if (updateType === 'websocket-push' && !previous && previousValue !== null) {
            const record = requireRecord(previousValue, 'Previous model discovery snapshot');
            const { candidates: decoded, ...revision } = decodeModelDiscoverySnapshot(record);
            candidates = this.#index(record, decoded);
            previous = revision;
        }

        let lastRecord: JsonObject | null = null;
        const updates = updateType === 'websocket-push' && isJsonArray(payload) ? payload : [payload];
        for (const update of updates) {
            const record = requireRecord(update, 'Model discovery snapshot');
            const { candidates: decoded, ...revision } = decodeModelDiscoverySnapshot(record);
            if (updateType !== 'websocket-push') {
                candidates = this.#index(record, decoded);
            } else {
                const reset = readRequiredBooleanValue(record['reset'], 'Discovery delta reset');
                if (!previous || revision.instanceId !== previous.instanceId) {
                    if (!reset) throw new TypeError('Discovery delta requires an authoritative snapshot');
                    candidates = this.#index(record, decoded);
                } else {
                    if (revision.revision < previous.revision || revision.generation < previous.generation) continue;
                    const updatesById = this.#index(record, decoded);
                    if (revision.revision === previous.revision) {
                        const conflicts = revision.generation !== previous.generation || revision.running !== previous.running || revision.updatedAtMs !== previous.updatedAtMs || (reset && updatesById.size !== candidates.size) || [...updatesById].some(([id, candidate]) => stableJsonStringify(candidate) !== stableJsonStringify(candidates.get(id) ?? null));
                        if (conflicts) throw new TypeError('Discovery state conflicts at the same revision');
                        continue;
                    }
                    if (revision.revision !== previous.revision + 1) throw new TypeError('Discovery delta revision gap');
                    if (reset === (revision.generation === previous.generation)) throw new TypeError('Discovery reset does not match its generation');
                    if (reset) candidates.clear();
                    for (const [id, candidate] of updatesById) candidates.set(id, candidate);
                }
            }
            lastRecord = record;
            previous = revision;
        }

        if (!lastRecord || !previous) {
            this.#current = indexed;
            return previousValue === null ? null : requireRecord(previousValue, 'Previous model discovery snapshot');
        }
        const value = createImmutableResourceCollectionValue(lastRecord, 'candidates', candidates.values());
        this.#current = { value, revision: previous, candidates };
        return value;
    }

    #index(record: JsonObject, decoded: ModelDiscoverySnapshot['candidates']): Map<string, JsonObject> {
        const entries = record['candidates'];
        if (!isJsonArray(entries)) throw new TypeError('Model discovery candidates must be an array');
        return new Map(decoded.map((candidate, index) => [candidate.id, requireRecord(createImmutableResourceValue(entries[index] ?? null), 'Discovery candidate')]));
    }
}

const createModelDiscoveryResource = (): ResourceRegistrationConfig<JsonObject> => {
    const index = new ModelDiscoveryResourceIndex();
    return {
        websocketOnly: true,
        skipUnchangedTransform: true,
        normalize: (payload) => unwrap(payload),
        transform: (payload, context) => index.update(context?.previousValue ?? null, payload, context?.type ?? 'snapshot')
    };
};

export { createModelDiscoveryResource, ModelDiscoveryResourceIndex };
