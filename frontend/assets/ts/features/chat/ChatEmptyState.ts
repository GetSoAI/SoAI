/* SoAI - Chat feature empty state [frontend/assets/ts/features/chat/ChatEmptyState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AgentMode } from '@core/chat/agentMode.ts';
import { resolveAuthorityLockedControlLabel, type ConversationAuthorityLock } from '@core/chat/conversationAuthorityLock.ts';
import { dom } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { measureElementBorderBoxDimensions } from '@core/layout/elementGeometry.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import type { OverflowNavController } from '@core/ui/controls/OverflowNav.ts';
import { bindSuggestionCards, renderSuggestionCards } from '@core/ui/controls/suggestioncards/view.ts';
import { renderDropdownChevron } from '@core/ui/dropdown/chevron.ts';
import { renderAgentModeOptions } from '@features/chat/agent/agentModeLabels.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { CHAT_ICON_SIZE_LG, CHAT_ICON_SIZE_SM } from '@features/chat/chatConstants.ts';

interface ChatPageSuggestionConfig {
    icon: IconName;
    getTitle: () => string;
    getText: () => string;
}

interface EmptyStateLayout {
    sanitizer: {
        html: (value: string) => string;
        attribute: (value: string) => string;
    };
    getCachedIcon: (name: IconName, options?: IconOptions) => TrustedHtml;
    ctrlEnterSendRequired: boolean;
    isMac?: boolean;
}

interface ChatPageEmptyStateDependencies extends EmptyStateLayout {
    activeAgentMode: AgentMode;
    authorityLock: ConversationAuthorityLock | null;
    aiSetupResumeRoute: string | null;
}

const SUGGESTION_CONFIGS: readonly ChatPageSuggestionConfig[] = Object.freeze([
    { icon: 'explain', getTitle: () => i18n.t('chat.suggestions.explainTitle'), getText: () => i18n.t('chat.suggestions.explainText') },
    { icon: 'code', getTitle: () => i18n.t('chat.suggestions.codeTitle'), getText: () => i18n.t('chat.suggestions.codeText') },
    { icon: 'edit', getTitle: () => i18n.t('chat.suggestions.writeTitle'), getText: () => i18n.t('chat.suggestions.writeText') },
    { icon: 'mail', getTitle: () => i18n.t('chat.suggestions.emailReplyTitle'), getText: () => i18n.t('chat.suggestions.emailReplyText') },
    { icon: 'keypad', getTitle: () => i18n.t('chat.suggestions.solveTitle'), getText: () => i18n.t('chat.suggestions.solveText') },
    { icon: 'unit-convert', getTitle: () => i18n.t('chat.suggestions.unitConversionTitle'), getText: () => i18n.t('chat.suggestions.unitConversionText') },
    { icon: 'thinking', getTitle: () => i18n.t('chat.suggestions.brainstormTitle'), getText: () => i18n.t('chat.suggestions.brainstormText') },
    { icon: 'metrics', getTitle: () => i18n.t('chat.suggestions.analyzeTitle'), getText: () => i18n.t('chat.suggestions.analyzeText') },
    { icon: 'summarize', getTitle: () => i18n.t('chat.suggestions.summarizeTitle'), getText: () => i18n.t('chat.suggestions.summarizeText') },
    { icon: 'bug', getTitle: () => i18n.t('chat.suggestions.debugTitle'), getText: () => i18n.t('chat.suggestions.debugText') },
    { icon: 'law-scale', getTitle: () => i18n.t('chat.suggestions.compareTitle'), getText: () => i18n.t('chat.suggestions.compareText') },
    { icon: 'lowest-price', getTitle: () => i18n.t('chat.suggestions.lowestPriceTitle'), getText: () => i18n.t('chat.suggestions.lowestPriceText') },
    { icon: 'tasks', getTitle: () => i18n.t('chat.suggestions.planTitle'), getText: () => i18n.t('chat.suggestions.planText') },
    { icon: 'translate', getTitle: () => i18n.t('chat.suggestions.translateTitle'), getText: () => i18n.t('chat.suggestions.translateText') },
    { icon: 'book-open', getTitle: () => i18n.t('chat.suggestions.reviewTitle'), getText: () => i18n.t('chat.suggestions.reviewText') },
    { icon: 'simplify', getTitle: () => i18n.t('chat.suggestions.simplifyTitle'), getText: () => i18n.t('chat.suggestions.simplifyText') },
    { icon: 'sword', getTitle: () => i18n.t('chat.suggestions.roleplayTitle'), getText: () => i18n.t('chat.suggestions.roleplayText') },
    { icon: 'redo', getTitle: () => i18n.t('chat.suggestions.rewriteTitle'), getText: () => i18n.t('chat.suggestions.rewriteText') },
    { icon: 'news', getTitle: () => i18n.t('chat.suggestions.newsTitle'), getText: () => i18n.t('chat.suggestions.newsText') },
    { icon: 'search', getTitle: () => i18n.t('chat.suggestions.researchTitle'), getText: () => i18n.t('chat.suggestions.researchText') },
    { icon: 'glasses', getTitle: () => i18n.t('chat.suggestions.proofreadTitle'), getText: () => i18n.t('chat.suggestions.proofreadText') },
    { icon: 'outline', getTitle: () => i18n.t('chat.suggestions.outlineTitle'), getText: () => i18n.t('chat.suggestions.outlineText') },
    { icon: 'question', getTitle: () => i18n.t('chat.suggestions.quizTitle'), getText: () => i18n.t('chat.suggestions.quizText') },
    { icon: 'external-link', getTitle: () => i18n.t('chat.suggestions.expandTitle'), getText: () => i18n.t('chat.suggestions.expandText') },
    { icon: 'thumbs-down', getTitle: () => i18n.t('chat.suggestions.critiqueTitle'), getText: () => i18n.t('chat.suggestions.critiqueText') }
]);

class ChatPageEmptyState {
    #overflowNavController: OverflowNavController | null = null;
    #controlsObserver: ResizeObserver | null = null;
    #suggestionOrder: ChatPageSuggestionConfig[] | null = null;

    buildMarkup(dependencies: ChatPageEmptyStateDependencies): TrustedHtml {
        const { sanitizer: stringValue, getCachedIcon, activeAgentMode, authorityLock, aiSetupResumeRoute } = dependencies;
        const suggestions = renderSuggestionCards({
            action: CHAT_ACTIONS.SUGGESTION,
            listLabel: i18n.t('chat.empty.title'),
            cards: this.#getSuggestionOrder().map((config) => ({ id: config.icon, title: config.getTitle(), text: config.getText(), icon: getCachedIcon(config.icon, CHAT_ICON_SIZE_LG) }))
        });

        const modelIconHtml = getCachedIcon('model-default', CHAT_ICON_SIZE_SM).html;
        const modelLabelText = stringValue.html(i18n.t('chat.empty.modelLabel'));
        const selectModelText = stringValue.html(i18n.t('chat.sidebar.selectModel'));
        const modelIndicatorHtml = `<div class="chat-page-model-indicator" data-presence-atomic>
            <span class="chat-page-model-indicator-icon">${modelIconHtml}</span>
            <span class="chat-page-model-indicator-label">${modelLabelText}</span>
            <div class="model-selector chat-page-model-indicator-select page-header-filter-select" data-chat-model-control="true" data-scope="empty-state" aria-label="${selectModelText}" data-tooltip="${selectModelText}"></div>
        </div>`;

        const modeIconHtml = getCachedIcon('chat', CHAT_ICON_SIZE_SM).html;
        const modeChevronHtml = renderDropdownChevron(getCachedIcon, 'chat-page-mode-indicator-chevron');
        const modeLabel = i18n.t('chat.empty.modeLabel');
        const modeLabelText = stringValue.html(modeLabel);
        const modeIndicatorLockAttributes = authorityLock === null ? '' : ` data-settings-authority-lock="${stringValue.attribute(authorityLock.authorityType)}" data-tooltip="${stringValue.attribute(authorityLock.reason)}"`;
        const modeSelectLabelText = authorityLock === null ? modeLabelText : stringValue.attribute(resolveAuthorityLockedControlLabel(authorityLock, modeLabel));
        const modeSelectLockAttributes = authorityLock === null ? '' : ' disabled aria-disabled="true"';
        const modeIndicatorHtml = `<div class="chat-page-mode-indicator" data-presence-atomic${modeIndicatorLockAttributes}>
            <span class="chat-page-mode-indicator-icon">${modeIconHtml}</span>
            <span class="chat-page-mode-indicator-label">${modeLabelText}</span>
            <select class="chat-page-mode-indicator-select page-header-filter-select chat-agent-mode-control" data-agent-mode="${activeAgentMode}" aria-label="${modeSelectLabelText}"${modeSelectLockAttributes}>
                ${renderAgentModeOptions(stringValue, activeAgentMode)}
            </select>
            ${modeChevronHtml}
        </div>`;

        const indicatorRowHtml = `<div class="chat-page-indicator-row">
            ${modelIndicatorHtml}
            ${modeIndicatorHtml}
        </div>`;

        const modelShortcuts = `<div class="chat-page-shortcut">
                <kbd class="chat-page-kbd">Tab</kbd>
                <span class="chat-page-shortcut-label">${stringValue.html(i18n.t('chat.empty.shortcuts.queuePrompt'))}</span>
            </div>
            <div class="chat-page-shortcut">
                <kbd class="chat-page-kbd">Shift</kbd>
                <span class="chat-page-kbd-separator">+</span>
                <kbd class="chat-page-kbd">Tab</kbd>
                <span class="chat-page-shortcut-label">${stringValue.html(i18n.t('chat.empty.shortcuts.switchMode'))}</span>
            </div>
            <div class="chat-page-shortcut">
                <kbd class="chat-page-kbd">Esc</kbd>
                <span class="chat-page-shortcut-label">${stringValue.html(i18n.t('chat.empty.shortcuts.stop'))}</span>
            </div>`;
        const aiSetupLinkText = stringValue.html(i18n.t('wizard.aiSetup.resume.link'));
        const aiSetupLinkHtml = aiSetupResumeRoute === null ? '' : `<a class="chat-page-empty-state-setup-link" href="#${stringValue.attribute(aiSetupResumeRoute)}">${getCachedIcon('model-default', CHAT_ICON_SIZE_SM).html}<span>${aiSetupLinkText}</span></a>`;

        return ChatPageEmptyState.#layout(dependencies, { aiSetupLinkHtml, controls: indicatorRowHtml + suggestions.html, modelShortcuts });
    }

    static buildPeopleMarkup(dependencies: EmptyStateLayout, writable: boolean): TrustedHtml {
        return ChatPageEmptyState.#layout(dependencies, { writable });
    }

    static #layout(dependencies: EmptyStateLayout, content: { writable: boolean } | { aiSetupLinkHtml: string; controls: string; modelShortcuts: string }): TrustedHtml {
        const { sanitizer: stringValue, getCachedIcon, ctrlEnterSendRequired, isMac } = dependencies;
        const people = 'writable' in content;
        const writable = !people || content.writable;
        const headingLabel = writable ? i18n.t('chat.empty.title') : i18n.t('chat.conversation.messageCount', { count: 0 });
        const headingText = stringValue.html(headingLabel);
        const subtitleText = stringValue.html(people ? i18n.t('chat.people.emptyDescription') : i18n.t('chat.empty.description'));
        const modelShortcuts = people ? '' : content.modelShortcuts;
        const modificationKey = isMac ? '⌘' : 'Ctrl';
        const sendModifierHtml = ctrlEnterSendRequired ? `<kbd class="chat-page-kbd">${modificationKey}</kbd><span class="chat-page-kbd-separator">+</span>` : '';
        const shortcutsHtml = `<div class="chat-page-shortcuts glass-surface">
            <div class="chat-page-shortcut">
                ${sendModifierHtml}
                <kbd class="chat-page-kbd">Enter</kbd>
                <span class="chat-page-shortcut-label">${stringValue.html(i18n.t('chat.empty.shortcuts.send'))}</span>
            </div>
            <div class="chat-page-shortcut">
                <kbd class="chat-page-kbd">Shift</kbd>
                <span class="chat-page-kbd-separator">+</span>
                <kbd class="chat-page-kbd">Enter</kbd>
                <span class="chat-page-shortcut-label">${stringValue.html(i18n.t('chat.empty.shortcuts.newline'))}</span>
            </div>
            ${modelShortcuts}
        </div>`;
        const inputHintIcon = getCachedIcon('chevron-down', { size: 50, strokeWidth: 1 }).html;
        const inputHintHtml = `<div class="chat-page-input-hint" aria-hidden="true">${inputHintIcon}</div>`;

        const emptyStateIcon = getCachedIcon('chat', {
            size: 80,
            strokeWidth: 1.5,
            attributes: { 'aria-hidden': 'true', focusable: 'false' }
        }).html;
        const emptyStateIconHtml = `<div class="chat-page-empty-state-icon" aria-hidden="true">${emptyStateIcon}</div>`;

        return toTrustedUiHtml(`<div class="chat-page-empty-state" role="region" aria-label="${stringValue.attribute(headingLabel)}">
            <div class="chat-page-empty-state-header">
                <div class="chat-page-empty-state-title-row">
                    ${emptyStateIconHtml}
                    <h2 class="chat-page-empty-state-heading">${headingText}</h2>
                </div>
                ${writable ? `<p class="chat-page-empty-state-subtitle">${subtitleText}</p>` : ''}
                ${people ? '' : content.aiSetupLinkHtml}
            </div>
            ${people ? '' : content.controls}
            ${writable ? shortcutsHtml + inputHintHtml : ''}
        </div>`);
    }

    initializeOverflowNav(container: Element, addEventListener: (target: EventTarget, type: string, listener: EventListener, options?: AddEventListenerOptions) => () => void): void {
        this.dispose();

        this.#overflowNavController = bindSuggestionCards(container, addEventListener, 'center');
        const surface = dom.resolve('.chat-page-empty-state', container);
        if (!(surface instanceof HTMLElement)) return;
        const controls = dom.resolve('.chat-page-indicator-row', surface);
        if (!(controls instanceof HTMLElement)) return;

        const observer = new ResizeObserver((_entries, deliveredObserver) => {
            if (this.#controlsObserver !== deliveredObserver) return;
            const scrolls = getComputedStyleStrict(surface).overflowY === 'auto';
            const controlsAreSticky = getComputedStyleStrict(controls).position === 'sticky';
            const clearance = controlsAreSticky ? `${String(measureElementBorderBoxDimensions(controls).height)}px` : null;
            dom.setStyle(surface, '--chat-empty-state-controls-height', clearance);
            dom.setAttribute(surface, 'tabindex', scrolls ? '0' : null);
        });
        this.#controlsObserver = observer;
        observer.observe(surface, { box: 'border-box' });
        observer.observe(controls, { box: 'border-box' });
    }

    dispose(): void {
        this.#overflowNavController?.dispose();
        this.#overflowNavController = null;
        this.#controlsObserver?.disconnect();
        this.#controlsObserver = null;
    }

    #getSuggestionOrder(): ChatPageSuggestionConfig[] {
        if (this.#suggestionOrder) {
            return this.#suggestionOrder;
        }
        this.#suggestionOrder = this.#shuffleItems(SUGGESTION_CONFIGS);
        return this.#suggestionOrder;
    }

    #shuffleItems<T>(source: readonly T[]): T[] {
        const items = [...source];
        for (let index = items.length - 1; index > 0; index -= 1) {
            const randomIndex = Math.floor(Math.random() * (index + 1));
            const current = items[index];
            const swap = items[randomIndex];
            if (current === undefined || swap === undefined) {
                continue;
            }
            items[index] = swap;
            items[randomIndex] = current;
        }
        return items;
    }
}

export { ChatPageEmptyState };
export type { ChatPageSuggestionConfig, ChatPageEmptyStateDependencies };
