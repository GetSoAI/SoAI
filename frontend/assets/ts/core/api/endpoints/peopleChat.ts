/* SoAI - People WebUI transport [frontend/assets/ts/core/api/endpoints/peopleChat.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import type { ApiQueryParameters, RequestOptions } from '@core/api/types/request.ts';
import { type DirectoryRequest, type CatalogRequest, serializePeopleRuntime, serializePeopleRevision, serializePeopleSend, serializeCatalogQuery, serializeDirectoryQuery, decodeUpload, decodeDirectory, decodeOpenedThread, decodeCatalog, decodeThread, decodeDraft, decodeMessages, decodeRevision, decodeRead } from '@core/api/contracts/peopleChat.ts';

const createPeopleEndpoints = (api: ApiClientContext) => {
    const thread = (id: string): string => `/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}`;
    const uploadPath = (id: string, requestId: string) => `/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/uploads/${api.encodePathSegment(requestId)}`;
    const attachment = (id: string, fileId: string) => `/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/attachments/${api.encodePathSegment(fileId)}`;
    return {
        attachment,
        upload: async (id: string, bootId: string, requestId: string, file: File, signal: AbortSignal) => {
            const form = new FormData();
            form.append('file', file, file.name);
            return decodeUpload(await api.put(uploadPath(id, requestId), form, { headers: {}, signal, query: serializePeopleRuntime(bootId) }), id, bootId);
        },
        uploadReceipt: async (id: string, bootId: string, requestId: string, signal: AbortSignal) => decodeUpload(await api.post(uploadPath(id, requestId), {}, { signal }), id, bootId),
        withdraw: async (id: string, bootId: string, revision: number, fileId: string, signal: AbortSignal) => decodeRevision(await api.delete(attachment(id, fileId), { body: serializePeopleRevision(bootId, revision), signal })),
        directory: async (query: DirectoryRequest, signal: AbortSignal) => decodeDirectory(await api.get(`/api/v1/webui/people-chat/people`, { query: serializeDirectoryQuery(query), signal })),
        catalog: async (query: CatalogRequest, signal: AbortSignal) => decodeCatalog(await api.get(`/api/v1/webui/people-chat/threads`, { query: serializeCatalogQuery(query), signal })),
        open: async (peerId: number, bootId: string, signal: AbortSignal) => decodeOpenedThread(await api.put(`/api/v1/webui/people-chat/threads/by-peer/${api.encodePathSegment(peerId)}`, serializePeopleRuntime(bootId), { signal }), bootId),
        detail: async (id: string, signal: AbortSignal) => decodeThread(await api.get(thread(id), { signal }), id),
        draft: async (id: string, signal: AbortSignal) => decodeDraft(await api.get(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/draft`, { signal })),
        save: async (id: string, bootId: string, revision: number, body: string, files: string[], options: RequestOptions) => decodeRevision(await api.put(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/draft`, { ...serializePeopleRevision(bootId, revision), body, files }, options)),
        messages: async (id: string, query: ApiQueryParameters, signal: AbortSignal) => decodeMessages(await api.get(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/messages`, { query, signal }), id, query),
        send: async (id: string, bootId: string, requestId: string, revision: number, signal: AbortSignal) => decodeMessages(await api.post(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/messages`, serializePeopleSend(bootId, requestId, revision), { signal }), id),
        receipt: async (id: string, requestId: string, signal: AbortSignal) => decodeMessages(await api.get(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/receipts/${api.encodePathSegment(requestId)}`, { signal }), id),
        deleteMessage: async (id: string, bootId: string, messageId: string, revision: number, signal?: AbortSignal) => {
            const path = `/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/messages/${api.encodePathSegment(messageId)}`;
            const mutation = serializePeopleRevision(bootId, revision);
            return decodeRevision(await api.delete(path, { body: mutation, ...(signal ? { signal } : {}) }));
        },
        read: async (id: string, bootId: string, position: number, signal: AbortSignal) => decodeRead(await api.put(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/read`, { ...serializePeopleRuntime(bootId), position }, { signal })),
        updateMember: async (id: string, bootId: string, revision: number, settings: { title: string | null; color: string | null; favorite: boolean; archived: boolean }, signal: AbortSignal) => decodeRevision(await api.put(`/api/v1/webui/people-chat/threads/${api.encodePathSegment(id)}/settings`, { ...serializePeopleRevision(bootId, revision), ...settings }, { signal })),
        removeThread: async (id: string, revision: number, draft: ReturnType<typeof decodeDraft>, signal: AbortSignal) =>
            decodeRevision(
                await api.delete(thread(id), {
                    body: { ...serializePeopleRevision(draft.bootId, revision), 'draft_revision': draft.revision, 'staged_ids': draft.stagedIds },
                    signal
                })
            )
    };
};
type PeopleEndpoints = ReturnType<typeof createPeopleEndpoints>;
export { createPeopleEndpoints };
export type { PeopleEndpoints };
