/* SoAI - Authenticated Studio endpoints [frontend/assets/ts/core/api/endpoints/studio.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import type { RequestOptions } from '@core/api/types/request.ts';
import { serializeStudioTitle, decodeStudioTaskTitle, decodeStudioReceipt, decodeStudioDetail, decodeStudioHistory, decodeStudioOutputs, readStudioOutputIndex, serializeStudioSubmission, type StudioAdmissionIdentity, type StudioImageRequest } from '@core/api/contracts/studioContracts.ts';
import { decodeStudioContext } from '@core/api/contracts/studioContextContracts.ts';
import { decodeStudioDeletionReceipt, decodeStudioTitleWrites, serializeStudioDeletion, serializeStudioTitleEdits, type StudioTitleEdit } from '@core/api/contracts/studioDeletionContracts.ts';
import { STUDIO_PRESET_CONTRACTS } from '@core/api/contracts/studioPresetContracts.ts';
import type { TaskCancellationResponse } from '@core/api/contracts/systemContracts.ts';
import { requestTaskCancellation } from '@core/api/endpoints/taskCancellation.ts';
import { createPresetEndpoints } from '@core/presets/endpoints.ts';

const STUDIO_UI_MAX_TOTAL_COUNT = 99_999;

const createStudioEndpoints = (api: ApiClientContext) => {
    const pendingCancellations = new Map<string, Promise<TaskCancellationResponse>>();
    return {
        cancel: (taskId: string): Promise<TaskCancellationResponse> => {
            const pending = pendingCancellations.get(taskId);
            if (pending !== undefined) return pending;
            const cancellation = requestTaskCancellation(api, taskId).finally(() => pendingCancellations.delete(taskId));
            pendingCancellations.set(taskId, cancellation);
            return cancellation;
        },
        context: async (options?: RequestOptions) => decodeStudioContext(await api.get('/api/v1/studio/context', { ...options, cache: 'no-store' })),
        submit: async (request: StudioImageRequest, identity: StudioAdmissionIdentity, options?: RequestOptions) => {
            if (request.operation !== 'image_upscale' && request.totalCount !== undefined && request.totalCount > STUDIO_UI_MAX_TOTAL_COUNT) throw new RangeError('Studio WebUI limits jobs to 99,999 images.');
            const submission = serializeStudioSubmission(request, identity);
            return decodeStudioReceipt(await api.post('/api/v1/studio/tasks', submission, options));
        },
        history: async ({ hideUpscaledOriginals = false, ...query }: { limit?: number; cursor?: string; q?: string; operation?: string; status?: string; source?: string; hideUpscaledOriginals?: boolean } = {}, options?: RequestOptions) => decodeStudioHistory(await api.get('/api/v1/studio/tasks', { ...options, cache: 'no-store', query: hideUpscaledOriginals ? { ...query, 'hide_upscaled_originals': true } : query })),
        presets: createPresetEndpoints(api, '/api/v1/studio/presets', STUDIO_PRESET_CONTRACTS),
        rename: async (taskId: string, title: string, revision: number, options?: RequestOptions) => decodeStudioTaskTitle(await api.patch(`/api/v1/studio/tasks/${api.encodePathSegment(taskId)}/title`, serializeStudioTitle(title, revision), options)),
        editTitles: async (edits: readonly StudioTitleEdit[], options?: RequestOptions) => decodeStudioTitleWrites(await api.patch('/api/v1/studio/tasks/batch-edit', serializeStudioTitleEdits(edits), options), edits),
        deleteCreations: async (taskIds: readonly string[], requestId: string, options?: RequestOptions) => {
            const body = serializeStudioDeletion(requestId, taskIds);
            return decodeStudioDeletionReceipt(await api.post('/api/v1/studio/tasks/batch-delete', body, options), requestId, taskIds);
        },
        deletion: async (requestId: string, options?: RequestOptions) => decodeStudioDeletionReceipt(await api.get(`/api/v1/studio/tasks/batch-delete/${api.encodePathSegment(requestId)}`, { ...options, cache: 'no-store' }), requestId),
        get: async (taskId: string, options?: RequestOptions) => decodeStudioDetail(await api.get(`/api/v1/studio/tasks/${api.encodePathSegment(taskId)}`, { ...options, cache: 'no-store' })),
        refresh: async (taskId: string, options?: RequestOptions) => decodeStudioDetail(await api.get(`/api/v1/studio/tasks/${api.encodePathSegment(taskId)}`, { ...options, cache: 'no-store', query: { verify: true } })),
        outputs: async (taskId: string, query: { afterIndex?: number; limit?: number; verify?: boolean } = {}, options?: RequestOptions) => decodeStudioOutputs(await api.get(`/api/v1/studio/tasks/${api.encodePathSegment(taskId)}/outputs`, { ...options, cache: 'no-store', query: { 'after_index': query.afterIndex, limit: query.limit, verify: query.verify } })),
        original: async (taskId: string, index: number, options?: RequestOptions): Promise<Blob> => {
            const response = await api.get(`/api/v1/studio/tasks/${api.encodePathSegment(taskId)}/outputs/${readStudioOutputIndex(index)}/original`, { ...options, cache: 'no-store', rawResponse: true });
            if (!(response instanceof Response)) throw new TypeError('Studio original requires an authenticated byte response.');
            return await response.blob();
        },
        output: async (taskId: string, index: number, options?: RequestOptions): Promise<Response> => {
            const response = await api.get(`/api/v1/studio/tasks/${api.encodePathSegment(taskId)}/outputs/${readStudioOutputIndex(index)}`, { ...options, cache: 'no-store', rawResponse: true });
            if (!(response instanceof Response)) throw new TypeError('Studio output requires an authenticated byte response.');
            return response;
        }
    };
};

export { createStudioEndpoints, STUDIO_UI_MAX_TOTAL_COUNT };
