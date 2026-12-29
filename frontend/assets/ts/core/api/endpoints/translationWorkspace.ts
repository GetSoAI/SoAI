/* SoAI - Authenticated translation workspace endpoints [frontend/assets/ts/core/api/endpoints/translationWorkspace.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeTranslationReceipt, type TranslationAdmissionIdentity } from '@core/api/contracts/translationContracts.ts';
import { decodeWorkspace, serializeWorkspaceMutation, serializeWorkspaceAdmission, type TranslationWorkspaceDraft } from '@core/api/contracts/translationWorkspaceContracts.ts';
import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import type { RequestOptions } from '@core/api/types/request.ts';
import { executeMutationWithClockRecovery } from '@core/mutations/mutationExecution.ts';

const WORKSPACE_PATH = '/api/v1/translation/workspace';

const createTranslationWorkspaceEndpoints = (api: ApiClientContext) => ({
    get: async (options?: RequestOptions) => decodeWorkspace(await api.get(WORKSPACE_PATH, options)),
    save: async (userId: number, revision: string | null, draft: TranslationWorkspaceDraft, options?: RequestOptions) => decodeWorkspace(await api.put(WORKSPACE_PATH, serializeWorkspaceMutation(userId, revision, draft), options)),
    submit: async (userId: number, revision: string, draft: TranslationWorkspaceDraft, identity: TranslationAdmissionIdentity, options?: RequestOptions) => executeMutationWithClockRecovery(async (requestId) => decodeTranslationReceipt(await api.post('/api/v1/translation/workspace/tasks', serializeWorkspaceAdmission(userId, revision, draft, { requestId, runtimeId: identity.runtimeId }), options)), { requestId: identity.requestId, retainIdentityAfterAmbiguity: true })
});

export { createTranslationWorkspaceEndpoints };
