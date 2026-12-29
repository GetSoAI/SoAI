/* SoAI - Scoped preset library endpoints [frontend/assets/ts/core/presets/endpoints.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeNoContentResponse } from '@core/api/contracts/noContentContract.ts';
import { requireJsonResponse } from '@core/api/jsonResponse.ts';
import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import type { RequestOptions } from '@core/api/types/request.ts';
import type { PresetContractCodec, PresetCreateRequest, PresetListResponse, PresetRecord, PresetRenameRequest, PresetReplaceRequest, PresetResetResponse } from '@core/presets/contracts.ts';

interface PresetEndpoints<SectionId extends string> {
    list(options?: RequestOptions): Promise<PresetListResponse<SectionId>>;
    create(request: PresetCreateRequest<SectionId>, options?: RequestOptions): Promise<PresetRecord<SectionId>>;
    rename(presetId: string, request: PresetRenameRequest, options?: RequestOptions): Promise<PresetRecord<SectionId>>;
    replace(presetId: string, request: PresetReplaceRequest<SectionId>, options?: RequestOptions): Promise<PresetRecord<SectionId>>;
    delete(presetId: string, expectedRevision: number, options?: RequestOptions): Promise<void>;
    reset(options?: RequestOptions): Promise<PresetResetResponse>;
}

const createPresetEndpoints = <SectionId extends string>(api: ApiClientContext, base: string, codec: PresetContractCodec<SectionId>): PresetEndpoints<SectionId> => {
    const itemPath = (presetId: string): string => `${base}/${api.encodePathSegment(codec.serializePathId(presetId))}`;
    return {
        list: async (options = {}) => codec.decodeList(await requireJsonResponse(api.get(base, options), 'GET', base)),
        create: async (request, options = {}) => codec.decodeRecord(await requireJsonResponse(api.post(base, codec.serializeCreate(request), options), 'POST', base)),
        rename: async (presetId, request, options = {}) => codec.decodeRecord(await requireJsonResponse(api.patch(itemPath(presetId), codec.serializeRename(request), options), 'PATCH', itemPath(presetId))),
        replace: async (presetId, request, options = {}) => codec.decodeRecord(await requireJsonResponse(api.put(itemPath(presetId), codec.serializeReplace(request), options), 'PUT', itemPath(presetId))),
        delete: async (presetId, expectedRevision, options = {}) => {
            decodeNoContentResponse(await api.delete(itemPath(presetId), { ...options, query: codec.serializeDeleteQuery(expectedRevision) }), `${codec.label} delete response`);
        },
        reset: async (options = {}) => codec.decodeReset(await requireJsonResponse(api.delete(base, { ...options, query: { confirm: 'true' } }), 'DELETE', base))
    };
};

export { createPresetEndpoints };
export type { PresetEndpoints };
