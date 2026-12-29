/* SoAI - Browser recovery metadata for unresolved Chat admissions [frontend/assets/ts/features/chat/conversationinputs/conversationInputAdmissionStorage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import { readRequiredPositiveSafeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { readStorageJson, removeStorageKey, writeStorageJson } from '@core/storage/ttlStorageCache.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredNonEmptyStringValue } from '@core/types/payloadValueReaders.ts';

const readUnresolvedAdmission = (key: string): string | null => {
    const stored = readStorageJson('sessionStorage', key);
    if (stored === null) return null;
    const identity = requireRecord(stored, 'Unresolved Chat input');
    return readRequiredNonEmptyStringValue(identity['clientRequestId'], 'Unresolved Chat input request ID');
};

const persistUnresolvedAdmission = (key: string, clientRequestId: string): void => {
    if (!writeStorageJson('sessionStorage', key, { clientRequestId })) {
        throw new Error('Unable to persist the Chat input request identity.');
    }
};

const clearUnresolvedAdmission = (key: string, requestId: string): void => {
    try {
        if (readUnresolvedAdmission(key) === requestId) removeStorageKey('sessionStorage', key);
    } catch (error) {
        errorHandler.warn('conversationInputAdmissionStorage', 'Failed to clear settled Chat input identity', { error: ensureError(error) });
    }
};

export { clearUnresolvedAdmission, persistUnresolvedAdmission, readUnresolvedAdmission };

type PrivateAdmission = { clientRequestId: string; bootId: string; revision: number };

class PeopleAdmission {
    readonly #key: string;
    constructor(
        viewerId: number,
        threadId: string,
        private readonly type: 'person' | 'upload' = 'person'
    ) {
        this.#key = `soai.chat.unresolved-${type}:${viewerId}:${threadId}`;
    }

    read(attachmentId?: string): PrivateAdmission | null {
        const stored = attachmentId ? readStorageJson('localStorage', this.#key + ':' + attachmentId) : readStorageJson('sessionStorage', this.#key);
        if (stored === null) return null;
        const identity = requireRecord(stored, 'Private chat input');
        const clientRequestId = requireMutationRequestId(readRequiredNonEmptyStringValue(identity['clientRequestId'], 'clientRequestId'));
        if (this.type === 'upload' && identity['revision'] === undefined) {
            this.settle(clientRequestId);
            throw new Error('Missing private upload draft identity.');
        }
        const bootId = readRequiredNonEmptyStringValue(identity['bootId'], 'bootId');
        const revision = this.type === 'upload' && identity['revision'] === 0 ? 0 : readRequiredPositiveSafeIntegerValue(identity['revision'], 'revision');
        return { clientRequestId, bootId, revision };
    }

    retain(admission: PrivateAdmission): void {
        if (!writeStorageJson('sessionStorage', this.#key, admission)) throw new Error('Unable to retain private request identity.');
    }

    ready(attachmentId: string, admission: PrivateAdmission): void {
        if (!writeStorageJson('localStorage', this.#key + ':' + attachmentId, admission)) throw new Error('Unable to retain private upload receipt.');
    }

    confirm(attachmentId: string): void {
        const admission = this.read(attachmentId);
        if (!admission) return;
        this.settle(admission.clientRequestId);
        removeStorageKey('localStorage', this.#key + ':' + attachmentId);
    }

    settle(requestId: string): void {
        clearUnresolvedAdmission(this.#key, requestId);
    }
}
export { PeopleAdmission };
