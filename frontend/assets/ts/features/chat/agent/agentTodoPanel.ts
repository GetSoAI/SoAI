/* SoAI - Chat feature agent todo panel [frontend/assets/ts/features/chat/agent/agentTodoPanel.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { dom } from '@core/dom/dom.ts';
import { reconcileElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import type { AgentPlanStep } from '@core/chat/agentTypes.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { exitWithPresence, isPresenceExiting, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { revealWithPresence } from '@core/layout/header/dropdownController.ts';

const PLAN_STATUS_RANK: Readonly<Record<AgentPlanStep['status'], number>> = Object.freeze({
    'in_progress': 0,
    pending: 1,
    completed: 2
});

const sortPlanForDisplay = (plan: AgentPlanStep[]): AgentPlanStep[] => {
    return plan
        .map((entry, index) => ({ entry, index, rank: PLAN_STATUS_RANK[entry.status] }))
        .sort((left, right) => left.rank - right.rank || left.index - right.index)
        .map(({ entry }) => entry);
};

interface AgentTodoPanelDependencies {
    escapeHtml(value: string): string;
    getIcon(name: IconName, options?: IconOptions): TrustedHtml;
    hasPlan: boolean;
    planHasUnseenUpdate: boolean;
    desktopMenu: boolean;
    visible: boolean;
}

const renderTodoItems = (dependencies: AgentTodoPanelDependencies, todo: AgentPlanStep[]): string => {
    const rows = sortPlanForDisplay(todo)
        .map((entry) => {
            const label = dependencies.escapeHtml(entry.step);
            const statusClass = `agent-todo-item--${entry.status.replace(/_/g, '-')}`;
            return `<li class="agent-todo-item ${statusClass}"><span class="agent-todo-item-led" aria-hidden="true"></span><span class="agent-todo-item-text">${label}</span></li>`;
        })
        .join('');

    const itemsLabel = dependencies.hasPlan ? i18n.t('chat.agent.plan.items') : i18n.t('chat.agent.todo.items');
    return `<ul class="agent-todo-items" aria-label="${dependencies.escapeHtml(itemsLabel)}">${rows}</ul>`;
};

const renderViewPlanButton = (dependencies: AgentTodoPanelDependencies): string => {
    if (!dependencies.hasPlan) {
        return '';
    }
    const viewPlanLabel = dependencies.escapeHtml(i18n.t('chat.agent.plan.viewPlan'));
    const planIcon = renderIconSlot(dependencies.getIcon('plan', { size: dependencies.desktopMenu ? 14 : 24, strokeWidth: 1.5 }));
    const updateDot = dependencies.planHasUnseenUpdate ? '<span class="agent-todo-plan-update-count" aria-hidden="true"></span>' : '';
    return `<button type="button" class="agent-todo-panel-view-plan ui-button${dependencies.desktopMenu ? ' ui-button--titlebar' : ''}" data-action="chat:view-agent-plan" data-tooltip="${viewPlanLabel}" aria-label="${viewPlanLabel}"><span class="agent-todo-panel-view-plan-icon-wrapper">${planIcon}${updateDot}</span><span>${viewPlanLabel}</span></button>`;
};

const renderPanelHeader = (inputArguments: { dependencies: AgentTodoPanelDependencies; titleText: string }): string => {
    const { dependencies, titleText } = inputArguments;
    const escapedTitle = dependencies.escapeHtml(titleText);
    const headerClass = dependencies.desktopMenu ? 'agent-todo-panel-header ui-raised-header ui-raised-header--menu' : 'agent-todo-panel-header';
    const titleClass = dependencies.desktopMenu ? 'agent-todo-panel-title ui-raised-header__title' : 'agent-todo-panel-title';

    return `<div class="${headerClass}">` + `<div class="${dependencies.desktopMenu ? 'agent-todo-panel-header-label ui-raised-header__label' : 'agent-todo-panel-header-label'}"><span class="${titleClass}">${escapedTitle}</span></div>` + renderViewPlanButton(dependencies) + '</div>';
};

const renderAgentTodoPanel = (dependencies: AgentTodoPanelDependencies, todo: AgentPlanStep[]): string => {
    const titleText = i18n.t('chat.agent.todo.title');

    const panelClass = `agent-todo-panel${dependencies.desktopMenu ? ' agent-todo-panel--menu' : ''}`;
    const headerHtml = renderPanelHeader({ dependencies, titleText });
    const bodyHtml = `<div class="agent-todo-panel-body"><div class="agent-todo-panel-body-inner">${renderTodoItems(dependencies, todo)}</div></div>`;

    return `<section class="${panelClass}" aria-label="${dependencies.escapeHtml(titleText)}">${headerHtml}${bodyHtml}</section>`;
};

const resolveAgentTodoPanelRenderSignature = (dependencies: AgentTodoPanelDependencies, todo: AgentPlanStep[]): string => {
    return JSON.stringify({
        todo,
        desktopMenu: dependencies.desktopMenu,
        hasPlan: dependencies.hasPlan,
        planHasUnseenUpdate: dependencies.planHasUnseenUpdate
    });
};

const applyAgentTodoPanelVisibility = (container: HTMLElement, visible: boolean, desktopMenu: boolean, clear?: () => void): void => {
    const wasVisible = container.dataset['agentTodoPanelVisibility'] === 'visible';
    const layoutChanged = container.classList.contains('soai-dropdown-menu') !== desktopMenu;
    if (layoutChanged) prepareEnterWithPresence(container, false)();
    container.classList.toggle('soai-dropdown-menu', desktopMenu);
    syncAttributeValue(container, 'data-agent-todo-panel-visibility', visible ? 'visible' : 'hidden');
    if (desktopMenu) {
        if (visible) {
            syncAttributeValue(container, 'data-presence', '');
            syncAttributeValue(container, 'data-presence-visual-only', '');
            syncAttributeValue(container, 'data-presence-atomic', '');
            if (layoutChanged) {
                const start = prepareEnterWithPresence(container, !wasVisible, true);
                container.classList.remove('u-hidden');
                start();
            } else if (!wasVisible) revealWithPresence(container);
        } else if ((wasVisible && !layoutChanged) || isPresenceExiting(container)) {
            exitWithPresence(container, null, () => {
                container.classList.toggle('u-hidden', true);
                clear?.();
            });
        } else {
            container.classList.toggle('u-hidden', true);
            clear?.();
        }
    } else {
        container.removeAttribute('data-presence');
        container.removeAttribute('data-presence-visual-only');
        container.removeAttribute('data-presence-atomic');
        container.classList.remove('u-hidden');
        clear?.();
    }
    dom.setAttribute(container, 'inert', visible ? null : '');
};

const updateAgentTodoPanelElement = (container: HTMLElement, dependencies: AgentTodoPanelDependencies, todo: AgentPlanStep[]): void => {
    if (todo.length === 0) {
        applyAgentTodoPanelVisibility(container, false, dependencies.desktopMenu, () => {
            if (container.childElementCount > 0 || container.textContent !== '') dom.setHTML(container, toTrustedUiHtml(''), { escape: false });
            delete container.dataset['agentTodoPanelSignature'];
        });
        return;
    }
    const nextSignature = resolveAgentTodoPanelRenderSignature(dependencies, todo);
    const hasRenderedPanel = dom.resolve('.agent-todo-panel', container) instanceof HTMLElement;
    if (container.dataset['agentTodoPanelSignature'] !== nextSignature || !hasRenderedPanel) {
        const nextMarkup = renderAgentTodoPanel(dependencies, todo);
        const markup = toTrustedUiHtml(nextMarkup);
        reconcileElementChildrenFromTrustedHtml({ target: container, html: markup });
        container.dataset['agentTodoPanelSignature'] = nextSignature;
    }

    applyAgentTodoPanelVisibility(container, dependencies.visible, dependencies.desktopMenu);
};

export { updateAgentTodoPanelElement };
export type { AgentTodoPanelDependencies };
