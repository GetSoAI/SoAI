/* SoAI - Translate workspace dependencies and mutation outcomes [frontend/assets/ts/pages/translate/controllers/workspaceDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildTranslationTaskId, type TranslationAdmissionIdentity, type TranslationContext } from '@core/api/contracts/translationContracts.ts';
import { validWorkspaceSource, type TranslationWorkspace, type TranslationWorkspaceDraft } from '@core/api/contracts/translationWorkspaceContracts.ts';
import type { ApiClient } from '@core/api/service.ts';
import { APIError } from '@core/apiError.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { hasHandledOperationTask, markHandledOperationTask } from '@core/operationErrorNotifier.ts';
import { trimPythonWhitespace } from '@core/primitives/text.ts';
import type { translationDraftJournal } from '@pages/translate/state/pendingDraftState.ts';

interface WorkspaceHost {
    api: ApiClient;
    userId: number;
    signal: AbortSignal;
    current(): boolean;
    canMutate(): boolean;
    isComposing(): boolean;
    render(): void;
    report(error: Error): void;
    notify(message: string, type: 'error' | 'warning'): void;
    journal: ReturnType<typeof translationDraftJournal>;
}

interface WorkspaceSubmission extends TranslationAdmissionIdentity {
    revision: string;
    draft: TranslationWorkspaceDraft;
    status: 'sending' | 'unconfirmed' | 'accepted';
}

interface WorkspaceRecoveryState {
    workspace: Pick<TranslationWorkspace, 'taskId'> | null;
    cancellationRequested: boolean;
    taskEnded: boolean;
    conflict: boolean;
    retryNeeded: boolean;
    models: { unavailable: boolean };
}

type WorkspaceEligibleModels = { unavailable: boolean; value: Pick<TranslationContext, 'eligibleModels'> | null };

const confirmWorkspaceSubmission = async (api: ApiClient['translation'], userId: number, workspace: TranslationWorkspace, submission: WorkspaceSubmission, signal: AbortSignal): Promise<string | Error | null> => {
    const taskId = buildTranslationTaskId(userId, submission.requestId);
    if (workspace.taskId === taskId || submission.status === 'accepted') return taskId;
    try {
        const task = await api.get(taskId, { signal });
        if (task.taskId !== taskId) throw new TypeError('Translation result does not match the workspace request.');
        return taskId;
    } catch (error) {
        if (error instanceof APIError && error.status === 404) return null;
        return ensureError(error);
    }
};

const isDefinitiveWorkspaceRejection = (failure: Error): boolean => failure instanceof APIError && failure.status >= 400 && failure.status < 500 && ![408, 429, 499].includes(failure.status);

const sameTranslationInput = (first: TranslationWorkspaceDraft, second: TranslationWorkspaceDraft): boolean => first.text === second.text && first.sourceLanguage === second.sourceLanguage && first.targetLanguage === second.targetLanguage;

const sameDraft = (first: TranslationWorkspaceDraft, second: TranslationWorkspaceDraft): boolean => first.model === second.model && sameTranslationInput(first, second);

const eligibleWorkspaceDraft = (draft: TranslationWorkspaceDraft | null, limit: number, models: WorkspaceEligibleModels): boolean => !models.unavailable && draft !== null && draft.model !== null && models.value?.eligibleModels.includes(draft.model) === true && limit > 0 && trimPythonWhitespace(draft.text) !== '' && validWorkspaceSource(draft.text, limit);

const notifyWorkspaceOutcome = (notify: WorkspaceHost['notify'], previous: TranslationWorkspace | null, workspace: TranslationWorkspace, confirmedTask: string | null): void => {
    const taskId = previous?.taskId ?? confirmedTask;
    if (taskId === null || previous === null || (workspace.outcome !== 'failed' && workspace.outcome !== 'partial') || hasHandledOperationTask(taskId)) return;
    if (confirmedTask !== taskId && (previous.revision === workspace.revision || !sameDraft(previous.draft, workspace.draft))) return;
    markHandledOperationTask(taskId);
    notify(i18n.t('translation.page.failed'), 'error');
};

const swappedWorkspaceDraft = (draft: TranslationWorkspaceDraft | null, output: string | null, limit: number): TranslationWorkspaceDraft | null => {
    if (draft === null || draft.sourceLanguage === 'auto' || draft.sourceLanguage === draft.targetLanguage || (output !== null && !validWorkspaceSource(output, limit))) return null;
    return { ...draft, text: output ?? draft.text, sourceLanguage: draft.targetLanguage, targetLanguage: draft.sourceLanguage };
};

const workspaceEditorText = (text: string): string => text.replace(/\r\n?/gu, '\n');

const workspaceRecoveryNeeded = ({ workspace, cancellationRequested, taskEnded, conflict, retryNeeded, models }: WorkspaceRecoveryState): boolean => (workspace?.taskId != null ? (taskEnded || cancellationRequested) && retryNeeded : !conflict && (retryNeeded || models.unavailable));

export { workspaceEditorText, confirmWorkspaceSubmission, eligibleWorkspaceDraft, isDefinitiveWorkspaceRejection, notifyWorkspaceOutcome, sameDraft, sameTranslationInput, swappedWorkspaceDraft, workspaceRecoveryNeeded };
export type { WorkspaceHost, WorkspaceSubmission };
