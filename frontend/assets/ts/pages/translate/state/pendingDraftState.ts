/* SoAI - Translation draft recovery record [frontend/assets/ts/pages/translate/state/pendingDraftState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeWorkspaceDraft, decodeWorkspaceRevision, encodeWorkspaceDraft, type TranslationWorkspaceDraft } from '@core/api/contracts/translationWorkspaceContracts.ts';
import { deepEqual } from '@core/primitives/equality.ts';
import type { OptionalStorageRecords } from '@core/storage/service/types.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import { isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';

interface PendingDraft {
    revision: string | null;
    draft: TranslationWorkspaceDraft;
}

const RECORD_LIMIT = 2 * 1024 * 1024;

const translationDraftJournal = (storage: OptionalStorageRecords, userId: number, ownsSession: () => boolean) => {
    const key = `soai.translate.pending.${userId}.${windowIdentity.current()}`;
    let migratedLegacy: JsonObject | null = null;
    const write = (pending: PendingDraft): boolean => storage.writeOptionalRecord('sessionStorage', key, { version: 1, revision: pending.revision, draft: encodeWorkspaceDraft(pending.draft) }, RECORD_LIMIT, ownsSession).type === 'written';
    const clearMigratedLegacy = (): boolean => {
        if (migratedLegacy === null) return true;
        const current = storage.readOptionalRecord('localStorage', key, RECORD_LIMIT);
        if (current.type === 'unavailable') return false;
        if (current.type === 'value' && deepEqual(current.value, migratedLegacy, { nullishEqual: false }) && storage.removeOptionalRecord('localStorage', key, ownsSession).type !== 'removed') return false;
        migratedLegacy = null;
        return true;
    };
    return {
        read(): PendingDraft | null {
            const owned = storage.readOptionalRecord('sessionStorage', key, RECORD_LIMIT);
            const legacy = storage.readOptionalRecord('localStorage', key, RECORD_LIMIT);
            const record = owned.type === 'missing' ? legacy : owned;
            if (record.type === 'missing') return null;
            if (record.type !== 'value' || !isJsonObject(record.value) || record.value['version'] !== 1) throw new TypeError('Translation draft recovery is unavailable.');
            const pending = { revision: decodeWorkspaceRevision(record.value['revision']), draft: decodeWorkspaceDraft(record.value['draft']) };
            if (legacy.type === 'value' && deepEqual(record.value, legacy.value, { nullishEqual: false })) migratedLegacy = record.value;
            if (owned.type === 'missing' && write(pending)) clearMigratedLegacy();
            return pending;
        },
        write,
        clear(): boolean {
            return clearMigratedLegacy() && storage.removeOptionalRecord('sessionStorage', key, ownsSession).type === 'removed';
        }
    };
};

export { translationDraftJournal };
export type { PendingDraft };
