/* SoAI - Chat page shell sidebar markup [frontend/assets/ts/pages/chat/controllers/page/markup/chatPageShellSidebarMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderLabelAttributes } from '@core/security/public.ts';
import type { ChatPageMarkupContext } from '@features/chat/public.ts';
import { buildConversationToolbarMarkup } from '@pages/chat/widgets/conversationtoolbar/markup.ts';

const buildChatContainerAndSidebarMarkup = (context: ChatPageMarkupContext): string => {
    const { strings } = context;
    const toolbarHtml = buildConversationToolbarMarkup({
        toolbarExpand: strings.toolbarExpand,
        toolbarSelect: strings.toolbarSelect,
        toolbarArchive: strings.toolbarArchive,
        toolbarBatchArchive: strings.toolbarBatchArchive,
        toolbarBatchDelete: strings.toolbarBatchDelete,
        toolbarBatchClone: strings.toolbarBatchClone,
        toolbarExitSelect: strings.toolbarExitSelect
    });
    return `
        <div class="chat-sidebar glass-surface-strong" data-presence-suspended inert>
        <div class="chat-sidebar-chrome">
        <div class="chat-sidebar-header" data-pane-page-header>
        <button type="button" class="chat-sidebar-toggle-btn chat-sidebar-header-toggle-btn ui-icon-button u-hidden" data-action="chat:toggle-sidebar" ${renderLabelAttributes(strings.toggleSidebar)}></button>
        <button type="button" class="new-conversation-btn ui-icon-button" data-action="chat:new-conversation" ${renderLabelAttributes(strings.newConversation)}></button>
        <div class="model-selector page-header-filter-select" data-chat-model-control="true" data-scope="sidebar" ${renderLabelAttributes(strings.selectModel)}></div>
        </div>
        <div id="chat-search-container" class="chat-search-container"><button type="button" class="favorite-toggle-btn chat-header-action ui-button ui-icon-button" data-action="chat:toggle-favorites" ${renderLabelAttributes(strings.toggleFavorites)}><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label">${strings.toggleFavorites}</span></button></div>
        </div>
        <div class="conversation-list-empty u-hidden" id="conversations-list-empty"></div>
        <div class="conversations-list ui-recessed-surface" id="conversations-list"></div>
        ${toolbarHtml}
        </div>
        `;
};

export { buildChatContainerAndSidebarMarkup };
