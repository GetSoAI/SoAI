/* SoAI - Conversation input server reconciliation [frontend/assets/ts/features/chat/conversationinputs/conversationInputSync.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { serverEpochMs } from '@core/time/clock.ts';
import { formatConversationInputFailure } from '@features/chat/conversationinputs/conversationInputFailurePresentation.ts';
import { sleepMsAbortable } from '@core/primitives/sleepMsAbortable.ts';
import { APIError, isNetworkError } from '@core/apiError.ts';
import { readApiRetryAfterSeconds } from '@core/api/errorPayloads.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { isAbortError, raceWithAbortSignal, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { ConversationInputFailureCursor, ConversationInputListResponse } from '@core/api/contracts/chatQueueDraftContracts.ts';
import type { ChatConversationInputsManagerDependencies, ConversationInput } from '@features/chat/conversationinputs/ConversationInputTypes.ts';
import type { ConversationInputQueueSnapshot, ConversationInputStateStore } from '@features/chat/conversationinputs/ConversationInputStateStore.ts';
import { normalizeConversationId } from '@features/chat/validation/ids.ts';

const QUEUE_REFRESH_RETRY_DELAYS_MS = [250, 1000, 3000];
const QUEUE_REFRESH_MAX_RETRY_DELAY_MS = 3000;

const compareFailurePosition = (time: number, inputId: string, otherTime: number, otherInputId: string): number => time - otherTime || (inputId < otherInputId ? -1 : Number(inputId > otherInputId));

const refreshFailureHistory = (previous: ConversationInputQueueSnapshot | null, response: ConversationInputListResponse): Omit<ConversationInputQueueSnapshot, 'updatedAt' | 'stale' | 'failureHistoryRevision'> => {
    const { failures, nextFailureCursor: cursor } = response;
    const previousHead = previous?.failures?.[0];
    if (!previous?.loadedOlderFailures || !previousHead || !failures || !cursor) {
        return { failures, nextFailureCursor: cursor, loadedOlderFailures: false };
    }
    const overlaps = compareFailurePosition(previousHead.terminalAtMs, previousHead.inputId, cursor.beforeTerminalAtMs, cursor.beforeInputId) >= 0;
    const previousCursor = previous.nextFailureCursor;
    const continuesOlderHistory = overlaps && (previousCursor === null || (previousCursor !== undefined && compareFailurePosition(previousCursor.beforeTerminalAtMs, previousCursor.beforeInputId, cursor.beforeTerminalAtMs, cursor.beforeInputId) <= 0));
    return {
        failures: [...failures, ...(previous.failures ?? []).filter((row) => compareFailurePosition(row.terminalAtMs, row.inputId, cursor.beforeTerminalAtMs, cursor.beforeInputId) < 0)],
        nextFailureCursor: continuesOlderHistory ? previousCursor : cursor,
        loadedOlderFailures: true
    };
};

const appendFailureHistory = (snapshot: ConversationInputQueueSnapshot | null, requested: ConversationInputFailureCursor, response: ConversationInputListResponse): boolean => {
    const activeCursor = snapshot?.nextFailureCursor;
    if (!snapshot || !activeCursor || snapshot.stale || !response.failures || compareFailurePosition(requested.beforeTerminalAtMs, requested.beforeInputId, activeCursor.beforeTerminalAtMs, activeCursor.beforeInputId) !== 0) return false;
    const previous = snapshot.failures ?? [];
    const next = response.nextFailureCursor;
    snapshot.failures = [...previous.filter((row) => compareFailurePosition(row.terminalAtMs, row.inputId, requested.beforeTerminalAtMs, requested.beforeInputId) >= 0), ...response.failures, ...(next ? previous.filter((row) => compareFailurePosition(row.terminalAtMs, row.inputId, next.beforeTerminalAtMs, next.beforeInputId) < 0) : [])];
    snapshot.nextFailureCursor = next;
    snapshot.loadedOlderFailures = true;
    return true;
};

const syncConversationInputs = async (inputArguments: { conversationId: string; dependencies: ChatConversationInputsManagerDependencies; store: ConversationInputStateStore; signal: AbortSignal }): Promise<ConversationInput[]> => {
    const conversationId = normalizeConversationId(inputArguments.conversationId);
    if (!conversationId) {
        return [];
    }
    const version = inputArguments.store.beginSync(conversationId);
    const { dependencies, signal, store } = inputArguments;
    const isCurrent = (): boolean => !signal.aborted && store.isSyncCurrent(conversationId, version);
    for (let attempt = 0; isCurrent(); attempt += 1) {
        let response: ConversationInputListResponse;
        try {
            response = await raceWithAbortSignal(dependencies.conversationInputsApi.list(conversationId, { signal }), signal);
        } catch (error) {
            const runtimeError = ensureError(error);
            if (!isCurrent() || isAbortError(runtimeError)) return [];
            if (store.markQueueReadStale(conversationId) && dependencies.getCurrentConversationId() === conversationId) {
                dependencies.updateInputQueuePreview();
            }
            const delay = QUEUE_REFRESH_RETRY_DELAYS_MS[attempt];
            const transient = isNetworkError(runtimeError) || (runtimeError instanceof APIError && (runtimeError.status === 408 || runtimeError.status === 429 || runtimeError.status >= 500));
            if (delay === undefined || !transient) throw runtimeError;
            const serverDelay = (readApiRetryAfterSeconds(runtimeError) ?? 0) * 1000;
            if (serverDelay > QUEUE_REFRESH_MAX_RETRY_DELAY_MS) throw runtimeError;
            await sleepMsAbortable(signal, Math.max(delay, serverDelay));
            continue;
        }
        if (!isCurrent()) return [];
        const previous = store.getQueueRead(conversationId);
        store.applySyncResult(conversationId, response.items, response.headInputId);
        store.recordQueueRead(conversationId, refreshFailureHistory(previous, response), serverEpochMs());
        if (dependencies.getCurrentConversationId() === conversationId) {
            dependencies.updateInputQueuePreview();
            const previousFailure = previous?.failures?.[0];
            const latestFailure = response.failures?.[0];
            if (previous?.failures && latestFailure && (!previousFailure || compareFailurePosition(latestFailure.terminalAtMs, latestFailure.inputId, previousFailure.terminalAtMs, previousFailure.inputId) > 0)) {
                dependencies.notifyQueueFailure?.(formatConversationInputFailure(latestFailure));
            }
        }
        return response.items;
    }
    return [];
};

type QueueRefresh = { message: string | null; controller: AbortController | null };

class ConversationInputRefreshQueue {
    readonly #pending = new Map<string, QueueRefresh>();
    readonly #dependencies: ChatConversationInputsManagerDependencies;
    readonly #store: ConversationInputStateStore;
    readonly #signal: AbortSignal;
    readonly #sync: (conversationId: string, signal: AbortSignal) => Promise<void>;
    #warning: { conversationId: string; controller: AbortController } | null = null;

    constructor(dependencies: ChatConversationInputsManagerDependencies, store: ConversationInputStateStore, signal: AbortSignal, sync: (conversationId: string, signal: AbortSignal) => Promise<void>) {
        this.#dependencies = dependencies;
        this.#store = store;
        this.#signal = signal;
        this.#sync = sync;
        signal.addEventListener('abort', () => this.#dismissWarning(), { once: true });
    }

    dismissWarningOutside(conversationId: string | null): void {
        if (this.#warning?.conversationId !== conversationId) this.#dismissWarning();
    }

    #dismissWarning(): void {
        this.#warning?.controller.abort();
        this.#warning = null;
    }

    #notifyRefreshWarning(conversationId: string): void {
        if (this.#warning?.conversationId === conversationId || !this.#dependencies.notifyQueueRefreshWarning) return;
        this.#dismissWarning();
        const controller = new AbortController();
        this.#warning = { conversationId, controller };
        this.#dependencies.notifyQueueRefreshWarning(i18n.t('chat.inputQueue.refreshFailed'), controller.signal);
    }

    request(conversationId: string, message: string): void {
        if (this.#signal.aborted) return;
        const existing = this.#pending.get(conversationId);
        if (existing !== undefined) {
            existing.message = message;
            existing.controller?.abort();
            return;
        }
        const refresh = { message, controller: null };
        this.#pending.set(conversationId, refresh);
        terminateHandledPromise(Promise.resolve().then(() => this.#drain(conversationId, refresh)));
    }

    async #drain(conversationId: string, refresh: QueueRefresh): Promise<void> {
        try {
            while (!this.#signal.aborted && refresh.message !== null) {
                const message = refresh.message;
                refresh.message = null;
                const controller = new AbortController();
                refresh.controller = controller;
                try {
                    await runWithAbortSignalScope([this.#signal, controller.signal], (signal) => this.#sync(conversationId, signal));
                } catch (error) {
                    const failure = ensureError(error);
                    if (controller.signal.aborted || this.#signal.aborted || isAbortError(failure)) continue;
                    this.#dependencies.logWarning(message, failure);
                    const read = this.#store.getQueueRead(conversationId);
                    if ((!read || read.stale) && this.#dependencies.getCurrentConversationId() === conversationId) this.#notifyRefreshWarning(conversationId);
                } finally {
                    if (this.#warning?.conversationId === conversationId && this.#store.getQueueRead(conversationId)?.stale === false) this.#dismissWarning();
                }
            }
        } finally {
            this.#pending.delete(conversationId);
        }
    }
}

export { appendFailureHistory, ConversationInputRefreshQueue, syncConversationInputs };
