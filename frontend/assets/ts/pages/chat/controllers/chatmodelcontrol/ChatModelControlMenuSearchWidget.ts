/* SoAI - Chat model control menu search rendering and filtering [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuSearchWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import { type TrustedHtml } from '@core/security/public.ts';
import { uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { renderSearchFieldActions } from '@core/ui/searchField.ts';
import { isChatModelMenuEntryVisible } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuOptionsWidget.ts';

const CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR = '.chat-model-menu-search-input';

const renderChatModelMenuSearch = (inputArguments: { users: boolean; query: string; listId: string; busy: boolean }): TrustedHtml => {
    const placeholder = inputArguments.users ? i18n.t('chat.modelControl.searchUsers') : i18n.t('chat.modelControl.searchPlaceholder');
    return uiHtml`<div${uiAttributes({ class: 'chat-model-menu-search searchbar-container searchbar-container--control', 'aria-busy': inputArguments.busy ? 'true' : null })}><input type="text"${uiAttributes({ class: 'searchbar-input chat-model-menu-search-input', role: 'combobox', 'aria-autocomplete': 'list', 'aria-expanded': 'true', 'aria-controls': inputArguments.listId, 'aria-label': placeholder, placeholder, value: inputArguments.query, autocomplete: 'off', spellcheck: 'false' })}>${renderSearchFieldActions()}</div>`;
};

const resolveChatModelMenuEmptyText = (users: boolean, query: string): string => (users ? i18n.t('chat.find.none') : query ? i18n.t('chat.modelControl.noSearchResults') : i18n.t('models.empty.noModels'));

const applyChatModelMenuSearchFilter = (menu: HTMLElement, query: string): void => {
    if (menu.dataset['menuView'] !== 'models') return;
    let visible = 0;
    for (const entry of dom.resolveAll('.chat-model-menu-list > .chat-model-menu-option, .chat-model-menu-group', menu)) {
        const options = entry.classList.contains('chat-model-menu-group') ? dom.resolveAll(':scope > .chat-model-menu-option', entry) : [entry];
        let shown = 0;
        for (const option of options) {
            const match = option instanceof HTMLElement && isChatModelMenuEntryVisible(option.dataset['searchIndex'] ?? '', query);
            dom.toggleClass(option, 'u-hidden', !match);
            shown += match ? 1 : 0;
        }
        const heading = dom.resolve(':scope > .command-menu__heading', entry);
        if (heading) dom.toggleClass(heading, 'u-hidden', shown === 0);
        visible += shown;
    }
    const empty = dom.resolve('.chat-model-menu-empty', menu);
    if (!empty) return;
    const text = resolveChatModelMenuEmptyText(false, query);
    if (empty.textContent !== text) empty.textContent = text;
    dom.toggleClass(empty, 'u-hidden', visible > 0 || dom.resolve('.chat-model-menu-search[aria-busy="true"]', menu) !== null);
};

const applyChatModelMenuSearchInput = (input: HTMLInputElement): string => {
    const menu = input.closest('.chat-model-menu');
    if (!(menu instanceof HTMLElement)) throw new Error('Chat model menu search input requires an open menu');
    const query = normalizeSearchDisplayQuery(input.value);
    applyChatModelMenuSearchFilter(menu, query);
    const list = dom.resolve('.chat-model-menu-list', menu);
    if (list instanceof HTMLElement) list.scrollTop = 0;
    return query;
};

export { applyChatModelMenuSearchInput, CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR, renderChatModelMenuSearch, resolveChatModelMenuEmptyText };
