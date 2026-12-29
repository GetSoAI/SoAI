/* SoAI - Shared tasks task counter text [frontend/assets/ts/core/tasks/taskCounterText.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue } from '@core/dom/elementShellSynchronization.ts';
import { i18n } from '@core/i18n/index.ts';
import { isHTMLElement } from '@core/typeGuards.ts';

const TASK_COUNTER_OUTPUT_SELECTOR = '[data-task-counter-output="true"]';
const ZERO_TASK_COUNTER_HIDE_DELAY_MS = 5000;

const formatTrackedTaskCounter = (count: number): string => i18n.plural('taskManager.header.taskCounter', count, { count });

const zeroHideTimers = new WeakMap<HTMLElement, number>();

const applyTrackedTaskCounterOutputs = (root: Document, text: string, visible: boolean): void => {
    for (const counter of dom.resolveAll(TASK_COUNTER_OUTPUT_SELECTOR, root)) {
        if (!isHTMLElement(counter)) {
            throw new Error('Task counter output must be an HTMLElement');
        }
        dom.setText(counter, visible ? text : '');
        if (counter.hidden === visible) counter.hidden = !visible;
    }
};

const syncZeroHideTimer = (root: Document, source: HTMLElement, delayHide: boolean): void => {
    const previous = zeroHideTimers.get(source);
    if (!delayHide && previous === undefined) return;
    const view = source.ownerDocument.defaultView;
    if (!view) throw new Error('Task counter source requires a Window');
    if (previous !== undefined) {
        view.clearTimeout(previous);
        zeroHideTimers.delete(source);
    }
    if (!delayHide) return;
    const timer = view.setTimeout((): void => {
        zeroHideTimers.delete(source);
        if (source.dataset['taskCount'] !== '0') return;
        source.dataset['taskCounterVisible'] = 'false';
        if (source.isConnected) applyTrackedTaskCounterOutputs(root, '', false);
    }, ZERO_TASK_COUNTER_HIDE_DELAY_MS);
    zeroHideTimers.set(source, timer);
};

const syncTrackedTaskCounter = (count: number, root: Document, source: Element | null): void => {
    const text = formatTrackedTaskCounter(count);
    if (!isHTMLElement(source)) {
        throw new Error('Task counter source must be an HTMLElement');
    }
    const previousCount = Number(source.dataset['taskCount']);
    const wasVisible = source.dataset['taskCounterVisible'] === 'true';
    const shouldDelayZero = count === 0 && (wasVisible || previousCount > 0);
    const shouldShow = count > 0 || shouldDelayZero;
    syncAttributeValue(source, 'data-task-count', String(count));
    syncAttributeValue(source, 'data-task-counter-text', text);
    syncAttributeValue(source, 'data-task-counter-visible', String(shouldShow));
    applyTrackedTaskCounterOutputs(root, text, shouldShow);
    syncZeroHideTimer(root, source, shouldDelayZero);
};

export { formatTrackedTaskCounter, syncTrackedTaskCounter };
