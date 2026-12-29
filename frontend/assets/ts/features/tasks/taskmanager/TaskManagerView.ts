/* SoAI - Tasks feature task manager view [frontend/assets/ts/features/tasks/taskmanager/TaskManagerView.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { PRESENCE_SIGNATURE_ATTRIBUTE, reconcilePresenceList } from '@core/animations/presence/public.ts';
import { optionalTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { serializeElementToHtml } from '@core/dom/html.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireHeaderDropdownButton, requireHeaderDropdownElement } from '@core/layout/header/dropdownElements.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { syncTrackedTaskCounter } from '@core/tasks/taskCounterText.ts';
import { isHTMLElement, isObject, isString } from '@core/typeGuards.ts';
import { readRequiredTrimmedStringMessageValue } from '@core/types/payloadValueReaders.ts';
import { DROPDOWN_CHEVRON_OPTIONS } from '@core/ui/dropdown/chevron.ts';
import { getIcon, getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { setIconSlot } from '@core/ui/icons/view.ts';
import { syncDeterminateProgress } from '@core/ui/progressWidths.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { PluginEntry } from '@features/tasks/taskmanager/taskManagerModels.ts';
import { buildOperationSignature, renderOperationRow, resolveOperationContext, resolveOperationRowState, resolveStopAllTargets } from '@features/tasks/taskmanager/service.ts';
import type { TaskManagerElements, TaskManagerStoreApi } from '@features/tasks/taskmanager/taskManagerTypes.ts';

interface StatusManagerContract {
    createIndicator: (status: string) => HTMLElement;
}

const resolveTaskRowKey = (child: HTMLElement): string | null => (child.classList.contains('task-item') ? (optionalTrimmedDataAttribute(child, 'task-key') ?? null) : null);

class TaskManagerView {
    #store: TaskManagerStoreApi;
    #statusManager: StatusManagerContract;
    #stopIconMarkup: ReturnType<typeof getIconSync> | null = null;
    #listStructureSignature: string | null = null;
    #rowOrderByPluginKey = new Map<string, string>();

    constructor(options: { store: TaskManagerStoreApi; statusManager: StatusManagerContract }) {
        this.#store = options.store;
        this.#statusManager = options.statusManager;
    }

    reset(): void {
        this.#stopIconMarkup = null;
        this.#listStructureSignature = null;
        this.#rowOrderByPluginKey.clear();
    }

    resolveElements(): TaskManagerElements {
        return {
            manager: requireHeaderDropdownElement('#header-task-manager', 'task manager container'),
            toggle: requireHeaderDropdownElement('.header-task-manager-toggle', 'toggle container'),
            panel: requireHeaderDropdownElement('#header-task-list-panel', 'task list panel'),
            list: requireHeaderDropdownElement('#task-list', 'task list'),
            stopAllButton: requireHeaderDropdownButton('.stop-all-tasks', 'stop-all'),
            title: requireHeaderDropdownElement('.header-task-manager-title', 'task title')
        };
    }

    async setupIcons(elements: TaskManagerElements): Promise<void> {
        const iconElement = dom.resolve('.stop-icon', elements.stopAllButton);
        if (!isHTMLElement(iconElement)) {
            throw new Error('TaskManager stop-all button must contain .stop-icon element');
        }
        const markup = await getIcon('stop', { size: 18, strokeWidth: 1.5 });
        setIconSlot(iconElement, markup, { className: iconElement.className });

        const chevronElement = dom.resolve('.ui-raised-header__chevron', elements.toggle);
        if (!isHTMLElement(chevronElement)) {
            throw new Error('TaskManager toggle must contain .ui-raised-header__chevron element');
        }
        const chevronMarkup = await getIcon('chevron-down', DROPDOWN_CHEVRON_OPTIONS);
        setIconSlot(chevronElement, chevronMarkup, { className: chevronElement.className });
    }

    applyLocalization(elements: TaskManagerElements, isExpanded: boolean): void {
        const toggleLabel = i18n.t('taskManager.actions.togglePanel');
        dom.setAttribute(elements.toggle, 'role', 'button');
        dom.setAttribute(elements.toggle, 'tabindex', '0');
        dom.setAttribute(elements.toggle, 'aria-controls', elements.panel.id);
        dom.setAttribute(elements.toggle, 'aria-label', toggleLabel);
        setTooltipText(elements.toggle, toggleLabel);
        const stopAllLabel = i18n.t('taskManager.actions.stopAll');
        dom.setAttribute(elements.stopAllButton, 'aria-label', stopAllLabel);
        setTooltipText(elements.stopAllButton, stopAllLabel);
        dom.setAttribute(elements.manager, 'aria-label', i18n.t('taskManager.aria.panel'));
        this.setExpandedState(elements, isExpanded);
        this.updateHeader(elements);
    }

    updateHeader(elements: TaskManagerElements): void {
        const taskCount = this.#store.getActivePluginCount();
        const headerLabel = dom.resolve('.header-task-manager-label', elements.toggle);
        syncTrackedTaskCounter(taskCount, elements.manager.ownerDocument, headerLabel);
        const hasTasks = taskCount > 0;
        const targets = resolveStopAllTargets(this.#store);
        const hasStopActions = targets.plugins.length > 0 || targets.operations.length > 0;
        elements.stopAllButton.toggleAttribute('hidden', !hasStopActions);

        if (hasTasks) {
            dom.setText(elements.title, i18n.t('taskManager.header.titleWithCount', { count: taskCount }));
        } else {
            dom.setText(elements.title, i18n.t('taskManager.actions.togglePanel'));
        }
    }

    setExpandedState(elements: TaskManagerElements, isExpanded: boolean): void {
        dom.setAttribute(elements.toggle, 'aria-expanded', isExpanded ? 'true' : 'false');
        dom.toggleClass(elements.manager, 'header-task-manager--expanded', isExpanded);
        dom.setAttribute(elements.panel, 'aria-hidden', isExpanded ? 'false' : 'true');
    }

    renderPluginList(elements: TaskManagerElements): void {
        this.updateHeader(elements);
        const pluginEntries: PluginEntry[] = [...this.#store.getActivePlugins()];
        const seenKeys = new Set(
            pluginEntries
                .map((point) => {
                    const key = this.#store.getPluginKey(point);
                    if (!key) {
                        throw new Error('TaskManager plugin entry missing plugin key');
                    }
                    return key;
                })
                .filter((key) => key)
        );
        this.#store.getActiveOperations().forEach((op) => {
            if (!op || !isObject(op)) {
                throw new Error('TaskManager encountered invalid operation record');
            }
            const pluginKey = op.pluginKey;
            if (!isString(pluginKey) || !pluginKey.trim()) {
                throw new Error('TaskManager operation missing pluginKey');
            }
            if (seenKeys.has(pluginKey)) {
                return;
            }
            const context = resolveOperationContext(op);
            pluginEntries.push({ name: context.name, state: 'PROCESSING', __synthetic: true, __pluginKey: pluginKey });
            seenKeys.add(pluginKey);
        });
        const orderedEntries = pluginEntries
            .map((plugin) => {
                const pluginKey = this.#store.getPluginKey(plugin);
                if (!pluginKey) {
                    throw new Error('TaskManager plugin ordering requires plugin key');
                }
                const order = this.#rowOrderByPluginKey.get(pluginKey) ?? `${plugin.__synthetic === true ? '1' : '0'}|${pluginKey}`;
                return { plugin, pluginKey, order };
            })
            .sort((left, right) => left.order.localeCompare(right.order, 'en'));
        this.#rowOrderByPluginKey = new Map(orderedEntries.map(({ pluginKey, order }) => [pluginKey, order]));
        const filteredEntries = orderedEntries.map(({ plugin }) => plugin);
        const operationLabelDependencies = {
            store: this.#store
        };
        const emptyStateHtml = uiHtml`<div class="task-list-empty" data-presence data-presence-atomic><p>${i18n.t('taskManager.messages.noActivePlugins')}</p></div>`;
        if (filteredEntries.length === 0) {
            reconcilePresenceList({ list: elements.list, rowsHtml: EMPTY_UI_HTML, emptyStateHtml, resolveRowKey: resolveTaskRowKey });
            this.#listStructureSignature = null;
            return;
        }
        const structureSignature = filteredEntries
            .map((plugin) => {
                const pluginName = this.#store.resolvePluginDisplayName(plugin);
                const pluginKey = this.#store.getPluginKey(plugin);
                if (!pluginKey) {
                    throw new Error('TaskManager plugin signature requires plugin key');
                }
                const status = String(plugin.state ?? 'UNKNOWN').toUpperCase();
                const isSynthetic = plugin.__synthetic === true;
                const displayStatus = isSynthetic ? 'PROCESSING' : status;
                const ops = this.#store.getOperationsForPlugin(plugin);
                const opsSignature = ops
                    .map((op) => buildOperationSignature(op))
                    .sort((left, right) => left.localeCompare(right, 'en'))
                    .join(',');
                return `${pluginKey}|${pluginName}|${displayStatus}|${isSynthetic ? '1' : '0'}|${opsSignature}`;
            })
            .sort((left, right) => left.localeCompare(right, 'en'))
            .join(';;');
        if (this.#listStructureSignature === structureSignature && elements.list.childElementCount > 0) {
            const rowsByOperation = new Map<string, HTMLElement>();
            for (const element of dom.resolveAll('.task-operation-row--inline[data-operation]', elements.list)) {
                if (!isHTMLElement(element)) continue;
                const opId = element.dataset['operation']?.trim();
                if (opId) rowsByOperation.set(opId, element);
            }
            let requiresFullRender = false;
            const operations = this.#store.getActiveOperations();
            for (const op of operations) {
                const opId = readRequiredTrimmedStringMessageValue(op.id, 'TaskManager operation requires an identifier for in-place update');
                const row = rowsByOperation.get(opId) || null;
                if (!row) {
                    requiresFullRender = true;
                    break;
                }
                const rowState = resolveOperationRowState(op, operationLabelDependencies);
                if (row.getAttribute(PRESENCE_SIGNATURE_ATTRIBUTE) === rowState.signature) {
                    continue;
                }
                const progressContainer = dom.resolve('.task-progress[role="progressbar"]', row);
                const progressBar = dom.resolve('.task-progress-bar', row);
                const labelElement = dom.resolve('.task-operation-label', row);
                const detailElement = dom.resolve('.task-operation-detail', row);
                if (!(progressContainer instanceof HTMLElement) || !(progressBar instanceof HTMLElement)) {
                    requiresFullRender = true;
                    break;
                }
                if (!(labelElement instanceof HTMLElement) || !(detailElement instanceof HTMLElement)) {
                    requiresFullRender = true;
                    break;
                }
                if (!rowState.indeterminate) {
                    const normalizedProgress = syncDeterminateProgress({
                        fillElement: progressBar,
                        progress: rowState.progress,
                        progressbarElement: progressContainer,
                        colorize: true
                    });
                    progressBar.dataset['progress'] = String(normalizedProgress);
                }
                dom.setText(labelElement, rowState.label);
                dom.setText(detailElement, rowState.detail);
                row.setAttribute(PRESENCE_SIGNATURE_ATTRIBUTE, rowState.signature);
            }
            if (!requiresFullRender) {
                return;
            }
        }
        const rowsHtml = joinUiHtml(
            filteredEntries.map((plugin) => {
                const pluginName = this.#store.resolvePluginDisplayName(plugin);
                const pluginKey = this.#store.getPluginKey(plugin);
                if (!pluginKey) {
                    throw new Error('TaskManager plugin rendering requires plugin key');
                }
                const status = String(plugin.state ?? 'UNKNOWN').toUpperCase();
                const isSynthetic = plugin.__synthetic === true;
                const isPersistent = plugin.isPersistent === true || this.#store.isPersistentStatus(status);
                const displayStatus = isSynthetic ? 'PROCESSING' : status;
                const indicatorMarkup = serializeElementToHtml(this.#statusManager.createIndicator(displayStatus));
                if (!indicatorMarkup) {
                    throw new Error(`Status manager failed to render indicator for ${displayStatus}`);
                }
                const operations = this.#store.getOperationsForPlugin(plugin);
                const hasActiveOperations = operations.length > 0;
                const shouldCancelOperations = operations.some((operation) => operation.cancelable === true);
                const canStopPlugin = !isPersistent && !isSynthetic && !hasActiveOperations;
                const pluginActionName = (isString(plugin.name) && plugin.name.trim()) || (isString(plugin.identifier) && plugin.identifier.trim()) || (isString(plugin.plugin) && plugin.plugin.trim()) || pluginName;
                const stopBtnTitle = shouldCancelOperations ? i18n.t('taskManager.actions.cancelOperation') : i18n.t('taskManager.actions.stopPlugin', { pluginName: pluginName });
                const stopBtn =
                    shouldCancelOperations || canStopPlugin
                        ? uiHtml`
                <button type="button" class="task-stop-btn" data-presence-key="stop" data-presence-visual-only
                data-plugin="${pluginActionName}"
                data-plugin-key="${pluginKey}"
                data-can-cancel="${shouldCancelOperations}"
                data-tooltip="${stopBtnTitle}"
                aria-label="${stopBtnTitle}">
                ${this.#getStopIconMarkup()}
                </button>
                `
                        : EMPTY_UI_HTML;
                return uiHtml`
            <div class="dropdown-item task-item" data-plugin="${pluginName}" data-task-key="${pluginKey}" data-presence data-presence-atomic data-presence-keyed>
            <div class="active-task-info" data-presence-key="info">
            <div class="plugin-status">${toTrustedUiHtml(indicatorMarkup)}</div>
            <div class="active-task-details" data-presence-keyed>
            <div class="active-task-name" data-presence-key="name">
            <span data-tooltip-overflow="text" class="task-name-text">${pluginName}</span>
            </div>
            ${joinUiHtml(operations.map((operation) => renderOperationRow(operation, operationLabelDependencies)))}
            </div>
            </div>
            ${stopBtn}
                 </div>`;
            })
        );
        reconcilePresenceList({ list: elements.list, rowsHtml, emptyStateHtml, resolveRowKey: resolveTaskRowKey });
        this.#listStructureSignature = structureSignature;
        for (const bar of dom.resolveAll('.task-progress-bar--determinate[data-progress]', elements.list)) {
            if (!isHTMLElement(bar)) continue;
            const value = Number(bar.dataset['progress']);
            if (Number.isFinite(value)) {
                syncDeterminateProgress({
                    fillElement: bar,
                    progress: value,
                    colorize: true
                });
            }
        }
    }

    #getStopIconMarkup(): ReturnType<typeof getIconSync> {
        if (this.#stopIconMarkup && this.#stopIconMarkup.html.trim()) {
            return this.#stopIconMarkup;
        }
        const markup = getIconSync('stop', { size: 14, strokeWidth: 1.5 });
        this.#stopIconMarkup = markup;
        return markup;
    }
}
export { TaskManagerView };
