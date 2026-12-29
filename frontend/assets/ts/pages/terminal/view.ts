/* SoAI - Terminal page rendering [frontend/assets/ts/pages/terminal/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderPageActionButton } from '@core/routing/pages/basepagelayout/view.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { TERMINAL_ACTION_CLEAR, TERMINAL_ACTION_FOCUS, TERMINAL_ACTION_TEXT_DECREASE, TERMINAL_ACTION_TEXT_INCREASE, TERMINAL_ACTION_TEXT_RESET, type TerminalActionId } from '@pages/terminal/actions.ts';

const command = (id: string, action: TerminalActionId, label: string, icon: IconName): TrustedHtml =>
    renderPageActionButton({
        type: 'button',
        id,
        content: uiHtml`${renderIconSlot(getIconSync(icon, { size: 20 }))}<span data-button-text>${label}</span>`,
        variant: 'ui-variant-neutral',
        ariaLabel: label,
        attributes: { 'data-action': action }
    });

export const renderTerminalPageView = (): TrustedHtml => {
    return uiHtml`<div id="terminal-root" class="terminal-page page-scrollable" data-section="terminal" data-page-transition-surface="true">
            <div class="terminal-container">
                <div class="terminal-toolbar page-actions--dropdown" data-pane-page-header>
                    <button class="terminal-btn ui-icon-button ui-variant-neutral" id="terminal-more" type="button" disabled aria-haspopup="true" aria-expanded="false" ${renderLabelAttributes(i18n.t('header.actions.moreActions'))}>${getIconSync('ellipsis', { size: 24, strokeWidth: 1.5 })}</button>
                    <div class="page-actions__menu" role="toolbar">
                        ${command('terminal-text-increase', TERMINAL_ACTION_TEXT_INCREASE, i18n.t('terminal.ariaLabels.increaseTextSize'), 'add')}
                        ${command('terminal-text-decrease', TERMINAL_ACTION_TEXT_DECREASE, i18n.t('terminal.ariaLabels.decreaseTextSize'), 'minus')}
                        ${command('terminal-text-reset', TERMINAL_ACTION_TEXT_RESET, i18n.t('terminal.ariaLabels.resetTextSize'), 'undo')}
                        ${command('terminal-clear', TERMINAL_ACTION_CLEAR, i18n.t('terminal.ariaLabels.clearTerminal'), 'clean')}
                    </div>
                </div>
                <div class="terminal-shell" id="terminal-shell" data-action="${TERMINAL_ACTION_FOCUS}"></div>
            </div>
        </div>`;
};

export const renderTerminalUnavailableHtml = (inputArguments: { title: string; message: string; escapeHtml: (value: string) => string }): string => {
    const titleHtml = inputArguments.escapeHtml(inputArguments.title);
    const messageHtml = inputArguments.escapeHtml(inputArguments.message);
    return `<div class="terminal-unavailable"><div class="terminal-unavailable-title">${titleHtml}</div><div class="terminal-unavailable-message">${messageHtml}</div></div>`;
};
