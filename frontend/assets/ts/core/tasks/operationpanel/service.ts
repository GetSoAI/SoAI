/* SoAI - Shared tasks operation panel service [frontend/assets/ts/core/tasks/operationpanel/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createOperationProgressReporter } from '@core/operationprogress/public.ts';
import type { OperationProgressData, OperationProgressReporter } from '@core/operationprogress/types.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { runCleanup } from '@core/lifecycle/cleanup.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolveTaskProgressState, type TaskProgressState } from '@core/tasks/operationPayloads.ts';
import { normalizeProgress } from '@core/primitives/progress.ts';
import { resolveTaskOperationDetailText, resolveTaskOperationLabelText } from '@core/tasks/operationText.ts';
import { resolveTaskOperationPluginName } from '@core/tasks/operationPlugin.ts';
import { requireTaskOperationsApi } from '@core/tasks/serviceAccess.ts';
import type { TaskOperationEntry, TaskOperationFilter, TaskOperationsApi } from '@core/tasks/protocols.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { isString } from '@core/typeGuards.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

interface PendingTaskOperation {
    runId: string;
    taskId: string | null;
    operation: TaskOperationEntry;
    details: string;
    presented: boolean;
}

interface PendingTaskOperationSource {
    getPendingOperations(): readonly PendingTaskOperation[];
    markPresented(runId: string): void;
    subscribe(listener: () => void): () => void;
}

interface TaskOperationPanelOptions {
    container: string | HTMLElement;
    filter: TaskOperationFilter;
    operationsApi?: TaskOperationsApi | undefined;
    pendingSource?: PendingTaskOperationSource | undefined;
    showCancel?: boolean | undefined;
    backgroundButtonId?: string | undefined;
    normalizeProgress?: ((value: JsonValue | null | undefined) => number) | undefined;
    onOperationsChanged?: ((operations: readonly TaskOperationEntry[], pendingCount: number) => void) | undefined;
}

const isPendingOperationMatch = (pending: PendingTaskOperation, operation: TaskOperationEntry): boolean => operation.id === pending.taskId || toTrimmedString(operation.meta?.['runId']) === pending.runId;

const buildQueuedBadgeMap = (operations: TaskOperationEntry[]): Map<string, string> => {
    const seenPluginNames = new Set<string>();
    const queuedBadges = new Map<string, string>();
    const downloads = operations.filter((operation) => operation.type === 'model-download');
    downloads.sort((first, second) => Number((second.progress ?? 0) > 0) - Number((first.progress ?? 0) > 0));
    for (const operation of downloads) {
        const pluginName = resolveTaskOperationPluginName(operation);
        if (!pluginName) {
            continue;
        }
        const pluginKey = pluginName.toLowerCase();
        if (seenPluginNames.has(pluginKey)) {
            queuedBadges.set(operation.id, i18n.t('taskManager.badges.queuedForPlugin', { plugin: pluginName }));
            continue;
        }
        seenPluginNames.add(pluginKey);
    }
    return queuedBadges;
};

class TaskOperationPanel {
    readonly #container: string | HTMLElement;
    readonly #filter: TaskOperationFilter;
    readonly #operationsApi: TaskOperationsApi;
    readonly #pendingSource: PendingTaskOperationSource | null;
    readonly #normalizeProgress: (value: JsonValue | null | undefined) => number;
    readonly #showCancel: boolean;
    readonly #backgroundButtonId: string | null;
    readonly #onOperationsChanged: ((operations: readonly TaskOperationEntry[], pendingCount: number) => void) | null;
    #reporter: OperationProgressReporter | null = null;
    #unsubscribe: (() => void) | null = null;
    #unsubscribePending: (() => void) | null = null;
    #attachmentGeneration = 0;
    readonly #renderedOperationIds = new Set<string>();

    constructor(options: TaskOperationPanelOptions) {
        this.#container = options.container;
        this.#filter = {
            ...options.filter,
            ...(options.filter.types ? { types: [...options.filter.types] } : {})
        };
        this.#operationsApi = options.operationsApi ?? requireTaskOperationsApi();
        this.#pendingSource = options.pendingSource ?? null;
        this.#normalizeProgress = options.normalizeProgress ?? ((value) => normalizeProgress(value) ?? 0);
        this.#showCancel = options.showCancel !== false;
        this.#backgroundButtonId = options.backgroundButtonId ?? null;
        this.#onOperationsChanged = options.onOperationsChanged ?? null;
    }

    attach(): void {
        this.detach();
        const attachmentGeneration = this.#attachmentGeneration + 1;
        this.#attachmentGeneration = attachmentGeneration;
        const reporter = createOperationProgressReporter(this.#container, {
            showCancel: this.#showCancel,
            backgroundButtonId: this.#backgroundButtonId,
            onCancel: (operationId: string): Promise<void> => this.#cancelOperation(operationId)
        });
        this.#reporter = reporter;
        const unsubscribe = this.#operationsApi.subscribeOperations(this.#filter, (operations) => {
            this.#render(operations, attachmentGeneration);
        });
        if (this.#attachmentGeneration !== attachmentGeneration || this.#reporter !== reporter) {
            runCleanup(unsubscribe, (runtimeError) => {
                errorHandler.warn('TaskOperationPanel', 'Superseded operation subscription cleanup failed', runtimeError);
            });
            return;
        }
        this.#unsubscribe = unsubscribe;
        this.#unsubscribePending =
            this.#pendingSource?.subscribe(() => {
                this.#render(this.#operationsApi.getOperations(this.#filter), attachmentGeneration);
            }) ?? null;
        if (this.#pendingSource) this.#render(this.#operationsApi.getOperations(this.#filter), attachmentGeneration);
    }

    detach(): void {
        this.#attachmentGeneration += 1;
        const unsubscribe = this.#unsubscribe;
        this.#unsubscribe = null;
        runCleanup(unsubscribe, (runtimeError) => {
            errorHandler.warn('TaskOperationPanel', 'Operation subscription cleanup failed', runtimeError);
        });
        const unsubscribePending = this.#unsubscribePending;
        this.#unsubscribePending = null;
        runCleanup(unsubscribePending, (runtimeError) => {
            errorHandler.warn('TaskOperationPanel', 'Pending operation subscription cleanup failed', runtimeError);
        });
        this.#reporter?.destroy();
        this.#reporter = null;
        this.#renderedOperationIds.clear();
    }

    refreshFilter(filter: TaskOperationFilter): void {
        this.#filter.types = filter.types;
        this.#filter.pluginKey = filter.pluginKey;
        this.#filter.pluginName = filter.pluginName;
        this.#filter.conversationId = filter.conversationId;
        if (this.#reporter) {
            this.#render(this.#operationsApi.getOperations(this.#filter), this.#attachmentGeneration);
        }
    }

    #render(operations: TaskOperationEntry[], attachmentGeneration: number): void {
        const reporter = this.#reporter;
        if (!reporter || attachmentGeneration !== this.#attachmentGeneration) {
            return;
        }
        const nextOperationIds = new Set<string>();
        const queuedBadges = buildQueuedBadgeMap(operations);
        const previousKeys = new Map<string, string>();
        const unclaimedPending: PendingTaskOperation[] = [];
        for (const pending of this.#resolvePendingOperations()) {
            const operation = operations.find((candidate) => isPendingOperationMatch(pending, candidate));
            if (!operation) {
                if (!pending.presented) unclaimedPending.push(pending);
                continue;
            }
            previousKeys.set(operation.id, pending.runId);
            this.#pendingSource?.markPresented(pending.runId);
        }
        for (const operation of operations) {
            nextOperationIds.add(operation.id);
            const progress = this.#normalizeProgress(operation.progress);
            const label = resolveTaskOperationLabelText(operation);
            const details = resolveTaskOperationDetailText(operation);
            const badge = queuedBadges.get(operation.id) ?? '';
            const state = badge ? 'pending' : this.#resolveProgressState(operation);
            const data: OperationProgressData = {
                progress,
                message: label,
                badge,
                details,
                state,
                cancelable: operation.cancelable === true,
                ...(this.#pendingSource ? { indeterminate: false, reserveControls: false } : {})
            };
            const previousKey = previousKeys.get(operation.id);
            if (previousKey === undefined) reporter.update(operation.id, data);
            else reporter.update(operation.id, data, previousKey);
        }
        for (const pending of unclaimedPending) {
            nextOperationIds.add(pending.runId);
            reporter.update(pending.runId, {
                message: resolveTaskOperationLabelText(pending.operation),
                badge: '',
                details: pending.details,
                state: 'downloading',
                cancelable: false,
                indeterminate: true,
                reserveControls: true
            });
        }
        for (const operationId of this.#renderedOperationIds) {
            if (!nextOperationIds.has(operationId)) {
                reporter.remove(operationId);
            }
        }
        this.#renderedOperationIds.clear();
        for (const operationId of nextOperationIds) {
            this.#renderedOperationIds.add(operationId);
        }
        if (this.#reporter === reporter && attachmentGeneration === this.#attachmentGeneration) {
            this.#onOperationsChanged?.(operations, unclaimedPending.length);
        }
    }

    #resolvePendingOperations(): readonly PendingTaskOperation[] {
        const types = this.#filter.types;
        return (this.#pendingSource?.getPendingOperations() ?? []).filter((pending) => !types || types.includes(pending.operation.type));
    }

    #resolveProgressState(operation: TaskOperationEntry): TaskProgressState {
        const meta = operation.meta;
        const taskStatus = meta?.['taskStatus'];
        return resolveTaskProgressState(isString(taskStatus) ? taskStatus : undefined);
    }

    async #cancelOperation(operationId: string): Promise<void> {
        await this.#operationsApi.cancelOperationById(operationId);
    }
}

const createTaskOperationPanel = (options: TaskOperationPanelOptions): TaskOperationPanel => new TaskOperationPanel(options);

export { TaskOperationPanel, createTaskOperationPanel };
export type { PendingTaskOperation, PendingTaskOperationSource, TaskOperationPanelOptions };
