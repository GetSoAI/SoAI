/* SoAI - Studio prompt translation and durable Stop recovery [frontend/assets/ts/pages/studio/services/translationPreparationDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioTranslationReference } from '@core/api/contracts/studioContracts.ts';
import { APIError } from '@core/apiError.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import { isAbortError, raceWithAbortSignal, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { createMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import type { StreamActionResult } from '@core/realtime/streammanager/types.ts';
import { isCancelledTaskStatus, isTerminalTaskStatus } from '@core/tasks/operationPayloads.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { isStudioMutationUncertain, STUDIO_RECOVERY_ATTEMPTS, studioRetryDelayMs } from '@pages/studio/services/recoveryPolicyDomain.ts';
import type { StudioMutationReceipts } from '@pages/studio/state/mutationReceiptsState.ts';

const TARGET_LANGUAGE = 'en';
const POSITIVE_ITEM = 'positive';
const NEGATIVE_ITEM = 'negative';

interface TranslationPreparationHooks {
    readonly receipts: StudioMutationReceipts;
    trackTranslation(taskId: string): StreamActionResult;
    preparing(text: string | null): void;
}

interface TranslationPreparation {
    readonly controller: AbortController;
    readonly requestId: string;
    readonly taskId: string;
    readonly admission: Promise<void>;
}

interface TranslatedPrompts {
    readonly reference: StudioTranslationReference;
    readonly positive: string;
    readonly negative: string | null;
}

class StudioTranslationPreparation {
    readonly #host: StudioPageHost;
    readonly #hooks: TranslationPreparationHooks;
    readonly #recovering = new Set<string>();
    readonly #reported = new Set<string>();
    #current: TranslationPreparation | null = null;

    constructor(host: StudioPageHost, hooks: TranslationPreparationHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    async run<Result>(prompt: string, negative: string, model: string, runtimeId: string, submit: (prompts: TranslatedPrompts) => Promise<Result>): Promise<Result | null> {
        if (this.#current !== null || !this.#host.canMutate()) return null;
        const controller = new AbortController();
        const requestId = createMutationRequestId();
        const taskId = this.#hooks.receipts.translationTaskId(requestId);
        const items = [{ id: POSITIVE_ITEM, text: prompt }, ...(negative === '' ? [] : [{ id: NEGATIVE_ITEM, text: negative }])];
        const admission = this.#host.api.translation.submit({ type: 'text', model, targetLanguage: TARGET_LANGUAGE, items }, { requestId, runtimeId }, { signal: this.#host.signal() }).then((receipt) => {
            if (receipt.taskId !== taskId) throw new TypeError('Studio returned a different translation task identity');
        });
        const preparation = { controller, requestId, taskId, admission };
        this.#current = preparation;
        this.#hooks.preparing(i18n.t('studio.translate.running'));
        try {
            const translated = await runWithAbortSignalScope([controller.signal, this.#host.signal()], async (signal): Promise<TranslatedPrompts | null> => {
                await raceWithAbortSignal(admission, signal);
                if (signal.aborted || !this.#host.isCurrent()) return null;
                const watcher = this.#hooks.trackTranslation(taskId);
                try {
                    await raceWithAbortSignal(watcher.finished, signal);
                } finally {
                    watcher.close?.();
                }
                if (signal.aborted || !this.#host.isCurrent()) return null;
                const task = await this.#host.api.translation.get(taskId, { signal });
                const result = task.result;
                if (task.taskId !== taskId || result?.outcome !== 'complete' || result.targetLanguage !== TARGET_LANGUAGE || result.items.length !== items.length) throw new TypeError('Studio translation result does not match the request');
                const positive = result.items.find((item) => item.id === POSITIVE_ITEM)?.translatedText;
                const translatedNegative = negative === '' ? null : result.items.find((item) => item.id === NEGATIVE_ITEM)?.translatedText;
                if (positive === undefined || translatedNegative === undefined) throw new TypeError('Studio translation result is missing an item');
                return { reference: { taskId, positiveItemId: POSITIVE_ITEM, ...(translatedNegative === null ? {} : { negativeItemId: NEGATIVE_ITEM }) }, positive, negative: translatedNegative };
            }).catch((error) => {
                if (this.#current === preparation && this.#host.isCurrent() && !isAbortError(ensureError(error))) this.#host.feedback.error(i18n.t('studio.translate.failed'));
                return null;
            });
            if (translated === null || this.#current !== preparation || !this.#host.canMutate()) return null;
            return submit(translated);
        } finally {
            if (this.#current === preparation) this.#clear();
        }
    }

    #clear(): void {
        this.#current = null;
        if (this.#host.isCurrent()) this.#hooks.preparing(null);
    }

    stop(): void {
        const preparation = this.#current;
        if (preparation === null || !this.#host.canMutate()) return;
        const { requestId, taskId, admission, controller } = preparation;
        if (!this.#hooks.receipts.add({ type: 'translation-stop', requestId, taskIds: [taskId] })) this.#host.feedback.warning(i18n.t('studio.results.storageUnavailable'));
        controller.abort();
        this.#clear();
        this.#cancel(requestId, taskId, admission);
    }

    recover(): void {
        for (const { requestId, taskIds } of this.#hooks.receipts.list('translation-stop')) {
            const [taskId] = taskIds;
            if (taskId !== undefined) this.#cancel(requestId, taskId);
        }
    }

    #cancel(requestId: string, taskId: string, admission?: Promise<void>): void {
        if (!this.#host.canMutate() || this.#recovering.has(requestId)) return;
        this.#recovering.add(requestId);
        this.#host.run('StudioCancelTranslation', async (signal) => {
            try {
                for (let attempt = 0; attempt < STUDIO_RECOVERY_ATTEMPTS; attempt += 1) {
                    if (signal.aborted || !this.#host.canMutate()) return;
                    try {
                        const cancellation = await this.#host.api.studio.cancel(taskId);
                        this.#settleStop(requestId, cancellation.status);
                        return;
                    } catch (error) {
                        const failure = ensureError(error);
                        if (signal.aborted || isAbortError(failure)) return;
                        const missing = failure instanceof APIError && failure.status === 404;
                        if (missing && attempt === 0 && admission !== undefined) {
                            const rejection = await raceWithAbortSignal(
                                admission.then(() => null, ensureError),
                                signal
                            );
                            if (rejection instanceof APIError && rejection.status === 422) {
                                this.#hooks.receipts.forget(requestId);
                                return;
                            }
                        }
                        try {
                            const task = await this.#host.api.translation.get(taskId, { signal });
                            if (task.taskId !== taskId) throw new TypeError('Studio returned a different translation task identity');
                            if (isTerminalTaskStatus(task.status)) {
                                this.#settleStop(requestId, task.status);
                                return;
                            }
                        } catch (error) {
                            const lookupFailure = ensureError(error);
                            if (!(lookupFailure instanceof APIError && lookupFailure.status === 404) && !isStudioMutationUncertain(lookupFailure)) throw lookupFailure;
                        }
                        if (!missing && !isStudioMutationUncertain(failure)) throw failure;
                        if (attempt + 1 === STUDIO_RECOVERY_ATTEMPTS) throw failure;
                        await waitForTimerDelay(this.#host.documentRef.defaultView, studioRetryDelayMs(failure, attempt), signal);
                    }
                }
            } catch (error) {
                const failure = ensureError(error);
                if (!signal.aborted && this.#host.isCurrent() && !isAbortError(failure) && !this.#reported.has(requestId)) {
                    this.#reported.add(requestId);
                    this.#host.feedback.warning(i18n.t('studio.translate.stopUnconfirmed', { reference: taskId }));
                }
            } finally {
                this.#recovering.delete(requestId);
            }
        });
    }

    #settleStop(requestId: string, status: string): void {
        if (!this.#host.isCurrent()) return;
        this.#hooks.receipts.forget(requestId);
        this.#reported.delete(requestId);
        if (isCancelledTaskStatus(status)) this.#host.announce(i18n.t('studio.translate.stopped'));
        else if (!isTerminalTaskStatus(status)) this.#host.announce(i18n.t('studio.status.cancelling'));
    }
}

export { StudioTranslationPreparation };
