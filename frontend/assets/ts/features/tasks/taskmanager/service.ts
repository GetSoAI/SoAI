/* SoAI - Tasks feature task manager service [frontend/assets/ts/features/tasks/taskmanager/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveTaskOperationDetailText, resolveTaskOperationLabelText, resolveTaskOperationMeta } from '@core/tasks/operationText.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiHtml } from '@core/security/uiHtml.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { readRequiredTrimmedStringMessageValue } from '@core/types/payloadValueReaders.ts';
import type { OperationEntry, OperationMeta, PluginEntry } from '@features/tasks/taskmanager/taskManagerModels.ts';
import type { TaskManagerStoreApi } from '@features/tasks/taskmanager/taskManagerTypes.ts';

interface OperationContext {
    name: string;
    meta: OperationMeta;
}

interface OperationLabelDependencies {
    store: Pick<TaskManagerStoreApi, 'normalizeProgress'>;
}

interface StopAllTargets {
    plugins: PluginEntry[];
    operations: OperationEntry[];
}

const resolveStopAllTargets = (store: TaskManagerStoreApi): StopAllTargets => {
    const operations = store.getActiveOperations();
    const protectedPluginKeys = new Set<string>();
    let hasUnownedProtectedOperation = false;
    for (const operation of operations) {
        if (operation.cancelable === true) continue;
        const pluginKey = operation.pluginKey || store.getPluginKey(operation.pluginName);
        if (pluginKey) protectedPluginKeys.add(pluginKey);
        else hasUnownedProtectedOperation = true;
    }
    const plugins = hasUnownedProtectedOperation
        ? []
        : store.getStoppablePlugins().filter((plugin) => {
              const pluginKey = store.getPluginKey(plugin);
              return pluginKey !== null && !protectedPluginKeys.has(pluginKey);
          });
    return { plugins, operations: store.getCancelableOperations() };
};

const resolveOperationContext = (op: OperationEntry): OperationContext => {
    const meta = resolveTaskOperationMeta(op);
    const pluginName = toTrimmedString(op.pluginName);
    const displayName = toTrimmedString(meta['displayName']);
    const metaPlugin = toTrimmedString(meta['plugin']);
    const resolved = pluginName || displayName || metaPlugin;
    if (!resolved) {
        throw new Error('TaskManager operation is missing plugin identification');
    }
    return { name: resolved, meta };
};

const buildOperationSignature = (op: OperationEntry): string => {
    const id = readRequiredTrimmedStringMessageValue(op.id, 'TaskManager operation signature requires an identifier');
    const type = toTrimmedString(op.type);
    const cancelable = op.cancelable === true ? '1' : '0';
    return `${id}:${type}:${cancelable}:${op.meta?.['indeterminate'] === true}`;
};

interface OperationRowState {
    id: string;
    progress: number;
    indeterminate: boolean;
    label: string;
    detail: string;
    signature: string;
}

const resolveOperationRowState = (op: OperationEntry, dependencies: OperationLabelDependencies): OperationRowState => {
    const id = readRequiredTrimmedStringMessageValue(op.id, 'TaskManager operation requires an identifier to render');
    const progress = dependencies.store.normalizeProgress(op.progress);
    const indeterminate = op.meta?.['indeterminate'] === true;
    const label = resolveTaskOperationLabelText(op);
    const detail = resolveTaskOperationDetailText(op);
    return { id, progress, indeterminate, label, detail, signature: JSON.stringify([indeterminate ? null : progress, label, detail]) };
};

const renderOperationRow = (op: OperationEntry, dependencies: OperationLabelDependencies): TrustedHtml => {
    const { id, progress, indeterminate, label, detail, signature } = resolveOperationRowState(op, dependencies);

    return uiHtml`<div class="task-operation-row task-operation-row--inline" data-operation="${id}" data-presence-signature="${signature}" data-presence-key="${id}" data-presence data-presence-atomic>
        <div data-tooltip-overflow="text" class="task-operation-label">${label}</div>
        <div data-tooltip-overflow="text" class="task-operation-detail">${detail}</div>
        <div class="task-progress task-progress--operation ${indeterminate ? 'task-progress--indeterminate' : ''}" role="progressbar" ${indeterminate ? EMPTY_UI_HTML : uiHtml`aria-valuenow="${progress}"`} aria-valuemin="0" aria-valuemax="100">
        <span class="task-progress-bar ${indeterminate ? '' : 'task-progress-bar--determinate'}" ${indeterminate ? EMPTY_UI_HTML : uiHtml`data-progress="${progress}"`}></span>
        </div>
        </div>`;
};

const resolveTaskStopButton = (target: EventTarget | null): HTMLElement | null => {
    if (!(target instanceof Element)) {
        return null;
    }
    const stopButton = target.closest('.task-stop-btn');
    return stopButton instanceof HTMLElement ? stopButton : null;
};

export { buildOperationSignature, renderOperationRow, resolveOperationContext, resolveOperationRowState, resolveStopAllTargets, resolveTaskStopButton };
