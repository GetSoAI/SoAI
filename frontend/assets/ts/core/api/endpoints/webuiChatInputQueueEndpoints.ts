/* SoAI - WebUI chat input queue API endpoint factory [frontend/assets/ts/core/api/endpoints/webuiChatInputQueueEndpoints.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import { decodeConversationInputCreated, decodeConversationInputList, decodeConversationInputReceipt, serializeConversationInputEnqueueRequest, type ConversationInputAdmission, type ConversationInputEnqueueRequest, type ConversationInputFailureCursor, type ConversationInputListResponse } from '@core/api/contracts/chatQueueDraftContracts.ts';
import { decodeNoContentResponse } from '@core/api/contracts/noContentContract.ts';
import type { WebuiConversationPaths } from '@core/api/endpoints/webuiConversationPaths.ts';

interface WebuiInputQueueEndpoints {
    list(id: string, options?: { signal?: AbortSignal; failureCursor?: ConversationInputFailureCursor }): Promise<ConversationInputListResponse>;
    enqueue(id: string, payload: ConversationInputEnqueueRequest): Promise<ConversationInputAdmission>;
    readAdmission(id: string, clientId: string, clientRequestId: string, signal: AbortSignal): Promise<ConversationInputAdmission | null>;
    cancel(id: string, inputId: string): Promise<void>;
    resume(id: string): Promise<void>;
}

const createInputQueueEndpoints = (api: ApiClientContext, paths: WebuiConversationPaths): WebuiInputQueueEndpoints => {
    return {
        list: async (id, options): Promise<ConversationInputListResponse> => {
            if (!options) return decodeConversationInputList(await api.get(paths.inputQueue(id)));
            const searchParameters = new URLSearchParams({ view: 'with-failures-v1' });
            if (options?.failureCursor) {
                searchParameters.set('before_terminal_at_ms', String(options.failureCursor.beforeTerminalAtMs));
                searchParameters.set('before_input_id', options.failureCursor.beforeInputId);
            }
            return decodeConversationInputList(await api.get(`${paths.inputQueue(id)}?${searchParameters}`, options?.signal ? { signal: options.signal } : {}));
        },
        enqueue: async (id, payload): Promise<ConversationInputAdmission> => decodeConversationInputCreated(await api.post(paths.inputQueue(id), serializeConversationInputEnqueueRequest(payload))),
        readAdmission: async (id, clientId, clientRequestId, signal): Promise<ConversationInputAdmission | null> => {
            const parameters = new URLSearchParams({ 'client_id': clientId, 'client_request_id': clientRequestId });
            return decodeConversationInputReceipt(await api.get(`${paths.inputQueue(id)}/admission?${parameters}`, { signal }));
        },
        cancel: async (id, inputId): Promise<void> => {
            decodeNoContentResponse(await api.delete(paths.inputQueuePrompt(id, inputId)), 'Conversation input cancellation response');
        },
        resume: async (id): Promise<void> => {
            decodeNoContentResponse(await api.post(paths.inputQueueResume(id)), 'Conversation input queue resume response');
        }
    };
};

export { createInputQueueEndpoints };
export type { WebuiInputQueueEndpoints };
