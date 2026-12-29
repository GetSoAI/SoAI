/* SoAI - Authenticated translation endpoints [frontend/assets/ts/core/api/endpoints/translation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import type { RequestOptions } from '@core/api/types/request.ts';
import { decodeTranslationContext, decodeTranslationReceipt, decodeTranslationTask, serializeTranslationSubmission, serializeTranslationAdmissionRetry, type TranslationAdmissionIdentity, type TranslationContext, type TranslationReceipt, type TranslationTask, type TranslationTextRequest } from '@core/api/contracts/translationContracts.ts';
import { executeMutationWithClockRecovery } from '@core/mutations/mutationExecution.ts';
import { createTranslationWorkspaceEndpoints } from '@core/api/endpoints/translationWorkspace.ts';

const createTranslationEndpoints = (api: ApiClientContext) => ({
    workspace: createTranslationWorkspaceEndpoints(api),
    context: async (options?: RequestOptions): Promise<TranslationContext> => decodeTranslationContext(await api.get('/api/v1/translation/context', options)),
    submit: async (request: TranslationTextRequest, identity: TranslationAdmissionIdentity, options?: RequestOptions): Promise<TranslationReceipt> => {
        const submission = serializeTranslationSubmission(request, identity);
        return executeMutationWithClockRecovery(async (requestId) => decodeTranslationReceipt(await api.post('/api/v1/translation/tasks', serializeTranslationAdmissionRetry(submission, requestId), options)), { requestId: identity.requestId, retainIdentityAfterAmbiguity: true });
    },
    get: async (taskId: string, options?: RequestOptions): Promise<TranslationTask> => decodeTranslationTask(await api.get(`/api/v1/translation/tasks/${api.encodePathSegment(taskId)}`, options))
});

export { createTranslationEndpoints };
