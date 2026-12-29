/* SoAI - Model test modal manager [frontend/assets/ts/features/modeldetail/modals/TestModalManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { resolveOperationCauseMessage } from '@core/errors/operationCausePresentation.ts';
import { isProviderBackedModelRecord } from '@core/models/modelDeletionEligibility.ts';
import { resolveProviderInferenceErrorMessage } from '@core/models/providerSetupErrors.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { resolveModelSelectionId } from '@core/models/modelIdentity.ts';
import { ModelTestStreamError } from '@core/openai/modelTestStreamOutcome.ts';
import { createWebSocketRunId } from '@core/websocketclient/runCorrelation.ts';
import { MODEL_DETAIL_TEST_MODAL_ID } from '@features/modeldetail/modals/constants.ts';
import { TEST_BUTTON_TOKENS } from '@features/modeldetail/modals/testmodalmanager/constants.ts';
import { ensureLogStream, runModelTestStream, teardownLogStream, updatePluginStatusDisplay } from '@features/modeldetail/modals/testmodalmanager/effects.ts';
import type { TestModalRuntimeContext } from '@features/modeldetail/modals/testmodalmanager/internalContracts.ts';
import { clearRequestDetails, updateRequestDetails } from '@features/modeldetail/modals/testmodalmanager/requestDetails.ts';
import { clearElapsedTimer, createInitialState, refreshElapsedDisplay, resetSession, setElapsedSpinnerVisible, setElapsedVisible, updateElapsedDisplay, updateResultMessage } from '@features/modeldetail/modals/testmodalmanager/state.ts';
import { appendFinalLogEntry, clearLogs, copyLogs, hideLogs, toggleLogsCollapse, updateToggleLogsButton } from '@features/modeldetail/modals/testmodalmanager/view.ts';
import type { TestModalManagerHost, TestModalManagerOptions, TestModalNotificationType, TestModalRequestStatus, TestModalState, TestModalStreamRequest, TestRunMode } from '@features/modeldetail/modals/TestModalManagerTypes.ts';

interface TestRunOutcome {
    status: Exclude<TestModalRequestStatus, 'running'>;
    message: string;
}

const TEST_RUN_NOTIFICATION_TYPES: Readonly<Record<TestRunOutcome['status'], TestModalNotificationType>> = Object.freeze({
    success: 'success',
    cancelled: 'info',
    error: 'error'
});

class TestModalManager {
    readonly modalId = MODEL_DETAIL_TEST_MODAL_ID;
    protected state: TestModalState;
    protected host: TestModalManagerHost;
    #testRunSequence = 0;

    constructor({ host }: TestModalManagerOptions) {
        if (!host) {
            throw new Error('TestModalManager requires a host');
        }
        this.host = host;
        this.state = createInitialState();
    }

    #getRuntimeContext(): TestModalRuntimeContext {
        return {
            host: this.host,
            state: this.state,
            modalId: this.modalId,
            modalRoot: this.host.model.modalPresenter.requireElement(this.modalId)
        };
    }

    #resolveModelIdForRequest(): string | null {
        const model = this.host.model.getModel();
        return model ? resolveModelSelectionId(model) || null : null;
    }

    #resolveModelLabel(modelId: string): string {
        return this.host.model.getModelDisplayName() || modelId;
    }

    #clearRun(context: TestModalRuntimeContext): void {
        resetSession(context);
        clearLogs(context);
        hideLogs(context);
    }

    #setTestButtonsDisabled(disabled: boolean): void {
        const modalRoot = this.host.model.modalPresenter.requireElement(this.modalId);
        TEST_BUTTON_TOKENS.forEach((token): void => {
            this.host.view.updateProperty(this.host.view.optionalUI(modalUiSelector(this.modalId, token), modalRoot), 'disabled', disabled);
        });
    }

    #notify(message: string, type: TestModalNotificationType = 'info'): void {
        this.host.view.showNotification(message, type);
    }

    toggleLogsCollapse(): void {
        toggleLogsCollapse(this.#getRuntimeContext());
    }

    copyLogs(): void {
        copyLogs(this.#getRuntimeContext());
    }

    updatePluginStatusDisplay(): void {
        updatePluginStatusDisplay(this.#getRuntimeContext());
    }

    dispose(): void {
        this.#testRunSequence += 1;
        const context = this.#getRuntimeContext();
        resetSession(context);
        teardownLogStream(context);
    }

    resetModal(): void {
        this.#testRunSequence += 1;
        const context = this.#getRuntimeContext();
        this.#clearRun(context);
        context.state.currentRequest = null;
        clearRequestDetails(context);
        updateResultMessage(context, i18n.t('modelDetail.modal.test.ready'));
        updateElapsedDisplay(context, 0);
        setElapsedVisible(context, false);
        setElapsedSpinnerVisible(context, false);
        teardownLogStream(context);
        context.state.logsCollapseController?.collapse({ persist: false, skip: true });
        this.updatePluginStatusDisplay();
    }

    openTestModal(): void {
        const context = this.#getRuntimeContext();
        const modelId = this.#resolveModelIdForRequest();
        if (!modelId) {
            this.#notify(i18n.t('modelDetail.notifications.testModelNotReady'), 'warning');
            return;
        }

        if (!this.state.active) {
            this.#clearRun(context);
        }

        this.host.view.updateText(this.host.view.optionalUI(modalUiSelector(this.modalId, 'title'), context.modalRoot), i18n.t('modelDetail.modal.test.title', { model: this.#resolveModelLabel(modelId) }));
        this.updatePluginStatusDisplay();
        updateResultMessage(context, i18n.t('modelDetail.modal.test.ready'));
        this.host.model.modalPresenter.open(this.modalId, { owner: this.host.owner });
    }

    async startTest(mode: TestRunMode): Promise<void> {
        return this.host.workflow.runWithBoundary('testModalManager:startTest', async (): Promise<void> => {
            await this.#startTestImpl(mode);
        });
    }

    #resolveFailureMessage(error: Error): string {
        const code = error instanceof ModelTestStreamError ? (error.failure?.code ?? null) : null;
        const model = this.host.model.getModel();
        const providerCause = model !== null && isProviderBackedModelRecord(model) ? resolveProviderInferenceErrorMessage(code) : null;
        const cause = resolveOperationCauseMessage(code) ?? providerCause;
        if (cause) return cause;
        return this.state.hasPluginError ? i18n.t('modelDetail.modal.test.errorPlugin') : i18n.t('modelDetail.modal.test.errorGeneric');
    }

    async #startTestImpl(mode: TestRunMode): Promise<void> {
        const context = this.#getRuntimeContext();
        const runSequence = ++this.#testRunSequence;
        const resolvedModelId = this.#resolveModelIdForRequest();
        if (!resolvedModelId) {
            this.#notify(i18n.t('modelDetail.notifications.testModelNotReady'), 'warning');
            return;
        }

        this.#clearRun(context);

        context.state.mode = mode;
        context.state.active = true;
        updateToggleLogsButton(context);
        context.state.logStartedAt = Date.now();

        const prompt = mode === 'short' ? i18n.t('modelDetail.modal.test.prompts.short') : i18n.t('modelDetail.modal.test.prompts.long');
        context.state.currentRequest = {
            id: createWebSocketRunId('ws_model_detail_test'),
            mode,
            prompt,
            modelId: resolvedModelId,
            modelLabel: this.#resolveModelLabel(resolvedModelId),
            startedAt: context.state.logStartedAt,
            completedAt: null,
            status: 'running',
            response: ''
        };

        updateRequestDetails(context);
        setElapsedVisible(context, true);
        setElapsedSpinnerVisible(context, true);
        ensureLogStream(context);

        context.state.elapsedStartTime = Date.now();
        refreshElapsedDisplay(context);
        clearElapsedTimer(context);
        context.state.elapsedTimerId = this.host.view.setTimer(
            (): void => {
                refreshElapsedDisplay(context);
            },
            250,
            { repeat: true }
        );

        this.#setTestButtonsDisabled(true);
        updateResultMessage(context, mode === 'short' ? i18n.t('modelDetail.modal.test.runningShort') : i18n.t('modelDetail.modal.test.runningLong'));

        const request: TestModalStreamRequest = {
            model: resolvedModelId,
            messages: [{ role: 'user', content: prompt }],
            stream: true
        };

        const controller = new AbortController();
        context.state.abortController = controller;
        let outcome: TestRunOutcome;

        try {
            const result = await runModelTestStream(context, request, controller.signal, runSequence, () => this.#testRunSequence);
            outcome = result === 'passed' ? { status: 'success', message: i18n.t('modelDetail.modal.test.success') } : { status: 'error', message: i18n.t('modelDetail.modal.test.emptyResponse') };
        } catch (error) {
            const runtimeError = ensureError(error);
            if (controller.signal.aborted) {
                outcome = { status: 'cancelled', message: i18n.t('modelDetail.modal.test.cancelled') };
            } else {
                if (runSequence === this.#testRunSequence) {
                    if (runtimeError instanceof ModelTestStreamError) {
                        errorHandler.warn('TestModalManager', 'Model test stream failed', runtimeError);
                    } else {
                        errorHandler.error('TestModalManager', 'Model test stream failed', runtimeError);
                    }
                }
                outcome = { status: 'error', message: this.#resolveFailureMessage(runtimeError) };
            }
        }

        if (runSequence !== this.#testRunSequence) {
            if (context.state.abortController === controller) {
                context.state.abortController = null;
            }
            return;
        }

        context.state.completed = true;
        context.state.active = false;
        context.state.abortController = null;
        refreshElapsedDisplay(context);
        clearElapsedTimer(context);
        setElapsedSpinnerVisible(context, false);
        teardownLogStream(context);
        this.#setTestButtonsDisabled(false);

        updateResultMessage(context, outcome.message);
        if (context.state.currentRequest) {
            context.state.currentRequest.status = outcome.status;
            context.state.currentRequest.completedAt = Date.now();
        }

        appendFinalLogEntry(context, outcome.status, outcome.message);
        this.#notify(outcome.message, TEST_RUN_NOTIFICATION_TYPES[outcome.status]);
        updateRequestDetails(context);
        updateToggleLogsButton(context);
    }
}

export { TestModalManager };
