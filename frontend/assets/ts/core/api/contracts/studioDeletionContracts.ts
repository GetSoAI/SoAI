/* SoAI - Studio creation deletion and batch title contracts [frontend/assets/ts/core/api/contracts/studioDeletionContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import { decodeStudioDeletionPhase, decodeStudioTaskTitle, type StudioDeletionState, type StudioTaskTitle } from '@core/api/contracts/studioContracts.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredNonEmptyStringValue, readRequiredTrimmedString } from '@core/types/payloadValueReaders.ts';

const STUDIO_BATCH_LIMIT = 50;

type StudioDeletionTarget = { taskId: string } & Omit<StudioDeletionState, 'requestId'>;
type StudioDeletionReceipt = { requestId: string; targets: StudioDeletionTarget[] };
type StudioTitleEdit = { taskId: string; title: string; expectedRevision: number };
type StudioTitleWrite = StudioTaskTitle & { taskId: string };

const requireBatch = <T>(items: readonly T[], label: string): readonly T[] => {
    if (items.length === 0 || items.length > STUDIO_BATCH_LIMIT) throw new RangeError(`${label} must include between 1 and ${String(STUDIO_BATCH_LIMIT)} items.`);
    return items;
};

const serializeStudioDeletion = (requestId: string, taskIds: readonly string[]): JsonObject => {
    const unique = [...new Set(requireBatch(taskIds, 'Studio deletion'))];
    if (unique.length !== taskIds.length) throw new TypeError('Studio deletion targets must be unique.');
    return { 'request_id': requestId, 'task_ids': unique };
};

const decodeStudioDeletionReceipt = (payload: ApiResponsePayload, requestId: string, taskIds?: readonly string[]): StudioDeletionReceipt => {
    const record = requireRecord(payload, 'Studio deletion receipt');
    if (readRequiredNonEmptyStringValue(record['request_id'], 'Studio deletion request') !== requestId) throw new TypeError('Studio returned a different deletion request.');
    const values = record['targets'];
    if (!Array.isArray(values) || values.length === 0 || values.length > STUDIO_BATCH_LIMIT) throw new TypeError('Studio deletion targets are invalid.');
    const targets = values.map((value) => {
        const target = requireRecord(value, 'Studio deletion target');
        return { taskId: readRequiredTrimmedString(target, 'task_id', 'Studio deletion target'), ...decodeStudioDeletionPhase(target) };
    });
    const returned = new Set(targets.map((target) => target.taskId));
    if (returned.size !== targets.length || (taskIds !== undefined && (returned.size !== taskIds.length || taskIds.some((taskId) => !returned.has(taskId))))) throw new TypeError('Studio deletion targets do not match the request.');
    return { requestId, targets };
};

const serializeStudioTitleEdits = (edits: readonly StudioTitleEdit[]): JsonObject => {
    const items = requireBatch(edits, 'Studio title edits');
    if (new Set(items.map((edit) => edit.taskId)).size !== items.length) throw new TypeError('Studio title edits must name each job once.');
    return { items: items.map((edit) => ({ 'task_id': edit.taskId, title: edit.title, 'expected_title_revision': edit.expectedRevision })) };
};

const decodeStudioTitleWrites = (payload: ApiResponsePayload, edits: readonly StudioTitleEdit[]): StudioTitleWrite[] => {
    const values = requireRecord(payload, 'Studio title edits')['items'];
    if (!Array.isArray(values) || values.length !== edits.length) throw new TypeError('Studio title edit results are invalid.');
    return values.map((value, index) => {
        const record = requireRecord(value, 'Studio title edit');
        const taskId = readRequiredTrimmedString(record, 'task_id', 'Studio title edit job');
        if (taskId !== edits[index]?.taskId) throw new TypeError('Studio title edit results are out of order.');
        return { taskId, ...decodeStudioTaskTitle(record) };
    });
};

export { decodeStudioDeletionReceipt, decodeStudioTitleWrites, serializeStudioDeletion, serializeStudioTitleEdits, STUDIO_BATCH_LIMIT };
export type { StudioDeletionReceipt, StudioDeletionTarget, StudioTitleEdit, StudioTitleWrite };
