/* SoAI - Per-account Studio mutation receipt lookups [frontend/assets/ts/pages/studio/state/mutationReceiptsState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildTranslationTaskId } from '@core/api/contracts/translationContracts.ts';
import { STUDIO_BATCH_LIMIT } from '@core/api/contracts/studioDeletionContracts.ts';
import { isMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import type { OptionalStorageRecords } from '@core/storage/service/types.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isStudioResultId } from '@pages/studio/state/resultsSession.ts';

interface StudioMutationReceipt {
    readonly type: 'submission' | 'deletion' | 'translation-stop';
    readonly requestId: string;
    readonly taskIds: readonly string[];
}

const MAX_RECEIPTS = 64;
const MAX_RECORD_LENGTH = 131072;

const decodeReceipt = (value: JsonValue, owner: string): StudioMutationReceipt | null => {
    if (!isJsonObject(value)) return null;
    const { type, requestId, taskIds } = value;
    if (typeof requestId !== 'string' || !isMutationRequestId(requestId)) return null;
    if (type === 'translation-stop') {
        const taskId = buildTranslationTaskId(owner, requestId);
        return Array.isArray(taskIds) && taskIds.length === 1 && taskIds[0] === taskId ? { type, requestId, taskIds: [taskId] } : null;
    }
    if (type !== 'submission' && type !== 'deletion') return null;
    if (!Array.isArray(taskIds) || taskIds.length === 0 || taskIds.length > (type === 'submission' ? 1 : STUDIO_BATCH_LIMIT) || !taskIds.every(isStudioResultId)) return null;
    return new Set(taskIds).size === taskIds.length ? { type, requestId, taskIds } : null;
};

class StudioMutationReceipts {
    readonly #storage: OptionalStorageRecords;
    readonly #key: string;
    readonly #canMutate: () => boolean;
    readonly #owner: string;
    readonly #pending: Map<string, StudioMutationReceipt>;

    constructor(storage: OptionalStorageRecords, owner: string, canMutate: () => boolean, pending = new Map<string, StudioMutationReceipt>()) {
        this.#storage = storage;
        this.#owner = owner;
        this.#key = `soai.studio.mutations.${encodeURIComponent(owner)}`;
        this.#canMutate = canMutate;
        this.#pending = pending;
    }

    submissionTaskId(requestId: string): string {
        return `soai::studio::submission::${this.#owner}::${requestId}`;
    }

    translationTaskId(requestId: string): string {
        return buildTranslationTaskId(this.#owner, requestId);
    }

    #read(): readonly StudioMutationReceipt[] | null {
        const record = this.#storage.readOptionalRecord('sessionStorage', this.#key, MAX_RECORD_LENGTH);
        if (record.type === 'missing') return [];
        if (record.type !== 'value' || !isJsonObject(record.value) || record.value['version'] !== 1) return null;
        const values = record.value['receipts'];
        if (!Array.isArray(values) || values.length > MAX_RECEIPTS) return null;
        const receipts = values.map((value) => decodeReceipt(value, this.#owner));
        const valid = receipts.filter((receipt) => receipt !== null);
        return valid.length === values.length && new Set(valid.map((receipt) => receipt.requestId)).size === valid.length ? valid : null;
    }

    list(type: StudioMutationReceipt['type']): readonly StudioMutationReceipt[] {
        const stored = this.#read() ?? [];
        return [...stored, ...Array.from(this.#pending.values()).filter((receipt) => !stored.some((entry) => entry.requestId === receipt.requestId))].filter((receipt) => receipt.type === type);
    }

    #write(receipts: readonly StudioMutationReceipt[]): boolean {
        if (!this.#canMutate() || this.#owner === 'anonymous' || receipts.length > MAX_RECEIPTS) return false;
        const values = receipts.map(({ type, requestId, taskIds }) => ({ type, requestId, taskIds: [...taskIds] }));
        return this.#storage.writeOptionalRecord('sessionStorage', this.#key, { version: 1, receipts: values }, MAX_RECORD_LENGTH, this.#canMutate).type === 'written';
    }

    add(receipt: StudioMutationReceipt): boolean {
        if (!this.#canMutate()) return false;
        const receipts = this.#read();
        const existing = receipts?.find((entry) => entry.requestId === receipt.requestId) ?? this.#pending.get(receipt.requestId);
        if (existing !== undefined) return existing.type === receipt.type && existing.taskIds.length === receipt.taskIds.length && receipt.taskIds.every((taskId) => existing.taskIds.includes(taskId));
        if (receipts !== null && this.#write([...receipts, receipt])) return true;
        this.#pending.set(receipt.requestId, receipt);
        return false;
    }

    forget(requestId: string): void {
        if (!this.#canMutate()) return;
        this.#pending.delete(requestId);
        const receipts = this.#read();
        if (receipts?.some((receipt) => receipt.requestId === requestId)) this.#write(receipts.filter((receipt) => receipt.requestId !== requestId));
    }
}

export { StudioMutationReceipts };
export type { StudioMutationReceipt };
