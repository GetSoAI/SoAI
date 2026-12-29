/* SoAI - Chat page main container markup [frontend/assets/ts/pages/chat/controllers/page/markup/chatPageMainContainerMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes } from '@core/security/public.ts';
import { CONVERSATION_TITLE_MAX_LENGTH, type ChatPageMarkupContext } from '@features/chat/public.ts';
import { renderChatHeaderOverflowComposerButtons, renderChatInputActionButtonsInline } from '@pages/chat/controllers/page/markup/ChatInputActionButtonsWidget.ts';
import { renderConversationFindMarkup, renderConversationFindSpatialMarkup } from '@pages/chat/controllers/conversationfind/view.ts';

const buildComposerControls = (strings: Pick<ChatPageMarkupContext['strings'], 'inputPlaceholder' | 'send'>) => {
    const input = (attributes: string) => `<textarea dir="auto" ${attributes} aria-label="${strings.inputPlaceholder}" placeholder="${strings.inputPlaceholder}" rows="1"></textarea>`;
    return {
        input: input('class="chat-input" data-presence-morph="manual"') + input('class="people-text" disabled data-private'),
        send: `<button type="button" class="chat-action-btn square-btn ui-icon-button" data-action="chat:send-or-stop" ${renderLabelAttributes(strings.send)} disabled></button>`
    };
};

const buildChatMainContainerMarkup = (context: ChatPageMarkupContext): string => {
    const { strings, sanitizer } = context;
    const controls = buildComposerControls(strings);
    const sidebarToggleButton = `<button type="button" class="chat-sidebar-toggle-btn ui-icon-button" data-action="chat:toggle-sidebar" ${renderLabelAttributes(strings.toggleSidebar)}></button>`;
    const editLabel = i18n.attr(sanitizer, 'common.edit');
    const agentCompactTooltip = i18n.t('chat.agent.compact.tooltip');
    const todoMenuLabel = i18n.t('chat.agent.todo.title');
    const newTitleAttr = i18n.attr(sanitizer, 'chat.conversation.newTitle');
    const presetsHoldHint = i18n.attr(sanitizer, 'common.holdShortcuts.presetsHint');
    const toolsHoldHint = i18n.attr(sanitizer, 'chat.holdShortcuts.toolsHint');
    const inputActionsInlineHtml = renderChatInputActionButtonsInline(context);
    const headerOverflowComposerButtonsHtml = renderChatHeaderOverflowComposerButtons(context);

    return `<div class="chat-main-container glass-surface-strong glass-surface--rounded">
        <div class="chat-plan-messages-region">
        <div class="agent-todo-panel-container" id="agent-todo-panel-container" data-agent-todo-panel-visibility="hidden" inert></div>
        <div class="chat-messages-area-shell">
        <div class="chat-messages-area">
        <div class="chat-conversation-header" data-pane-page-header>
        <div class="header-hit-area" aria-hidden="true"></div>
        <div class="chat-header-left">
	        ${sidebarToggleButton}
	        <div class="conversation-title-wrapper ui-inline-text-edit" data-presence-morph>
	        <button type="button" class="conversation-title ui-inline-text-edit__trigger" data-presence-visual-only data-action="chat:start-conversation-title-edit" ${renderLabelAttributes(i18n.t('common.edit'))}><span dir="auto" class="conversation-title-text ui-inline-text-edit__text">${strings.newTitle}</span><span class="conversation-title-automation-indicator u-hidden" aria-hidden="true"></span><span class="conversation-title-messaging-indicator u-hidden" aria-hidden="true"></span><span class="conversation-title-archive-indicator u-hidden" aria-hidden="true"></span></button>
	        <input dir="auto" type="text" class="conversation-title-input ui-inline-text-edit__input u-hidden" aria-label="${editLabel}" value="${newTitleAttr}" maxlength="${CONVERSATION_TITLE_MAX_LENGTH}">
	        <button type="button" class="conversation-title-save-btn ui-inline-text-edit__save ui-button ui-variant-accent u-hidden" data-action="chat:conversation-title-save" data-presence-visual-only ${renderLabelAttributes(strings.titleSave)}>${strings.saveCommon}</button>
	        <button type="button" class="conversation-title-cancel-btn ui-inline-text-edit__cancel ui-button ui-variant-neutral u-hidden" data-action="chat:conversation-title-cancel" data-presence-visual-only ${renderLabelAttributes(strings.titleCancel)}>${strings.cancelCommon}</button>
            ${renderConversationFindMarkup()}
	        </div>
        </div>
        <div class="chat-header-actions" data-presence>
        <div class="chat-header-overflow page-actions">
        <button type="button" class="chat-overflow-trigger ui-icon-button page-actions__trigger" ${renderLabelAttributes(strings.moreActions)} aria-haspopup="true" aria-expanded="false"><span class="ui-icon chat-action-icon" aria-hidden="true"></span></button>
        <div class="page-actions__menu page-actions__menu--split" role="toolbar" data-presence>
        <button type="button" class="agent-mode-cycle-btn ui-button page-actions__item" data-page-actions-menu-order="20" data-command-menu-group="chat" data-action="chat:cycle-agent-mode" data-agent-mode="chat" data-page-actions-menu-keep-open="true" data-presence-morph ${renderLabelAttributes(strings.agentModeCycleTooltip)}><span class="agent-mode-cycle-icon ui-icon" aria-hidden="true"></span><span class="agent-mode-cycle-label" data-button-text>${strings.agentModeChat}</span></button>
        <button type="button" class="agent-compact-btn chat-header-action ui-button page-actions__item page-actions__item--compact u-hidden" data-page-actions-menu-order="60" data-command-menu-group="chat" data-action="chat:compact-agent" ${renderLabelAttributes(agentCompactTooltip)}><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label" data-button-text>${strings.agentCompact}</span></button>
        <button type="button" class="export-btn chat-header-action ui-button page-actions__item page-actions__item--compact u-hidden" data-page-actions-menu-order="160" data-action="chat:export-conversation" ${renderLabelAttributes(strings.exportAction)}><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label" data-button-text>${strings.exportAction}</span></button>
        <button type="button" data-page-actions-menu-order="70" data-command-menu-group="chat" class="configuration-toggle-btn configuration-toggle-btn--dropdown chat-header-action ui-button page-actions__item page-actions__item--compact" data-action="chat:toggle-configuration" aria-description="${presetsHoldHint}" ${renderLabelAttributes(strings.configuration)}><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label" data-button-text>${strings.configuration}</span></button>
        ${headerOverflowComposerButtonsHtml}
        </div>
        </div>
        <button type="button" class="header-favorite-btn chat-header-action ui-button page-actions__item page-actions__item--compact" data-page-actions-menu-order="150" data-action="chat:toggle-current-favorite" data-page-actions-menu-keep-open="true" ${renderLabelAttributes(strings.toggleFavorite)} aria-pressed="false"><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label" data-button-text>${strings.toggleFavorite}</span></button>
        <button type="button" class="tools-toggle-btn chat-header-action ui-button page-actions__item page-actions__item--compact" data-page-actions-menu-order="30" data-command-menu-group="chat" data-action="chat:toggle-tools" data-page-actions-menu-keep-open="true" aria-description="${toolsHoldHint}" ${renderLabelAttributes(strings.toggleTools)} aria-pressed="false"><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label" data-button-text>${strings.toggleTools}</span></button>
        <button type="button" class="plan-bar-toggle-btn chat-header-action ui-button page-actions__item page-actions__item--compact ui-variant-violet u-hidden" data-page-actions-menu-order="50" data-command-menu-group="chat" data-action="chat:toggle-plan-bar" data-page-actions-menu-keep-open="true" aria-controls="agent-todo-panel-container" aria-expanded="true" ${renderLabelAttributes(todoMenuLabel)}><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span class="chat-action-label" data-button-text></span></button>
        <button type="button" class="configuration-toggle-btn ui-icon-button" data-action="chat:toggle-configuration" aria-description="${presetsHoldHint}" ${renderLabelAttributes(strings.configuration)}></button>
        </div>
        </div>
        <div class="chat-transcript-content"><div class="chat-messages" id="chat-messages"></div></div></div>
        <div class="chat-page-empty-state" data-state="loading" data-presence-visual-only hidden>
        <div class="chat-page-loading-row" role="status" aria-live="polite"><span class="loading-spinner chat-page-loading-spinner" aria-hidden="true"></span><p class="chat-page-empty-state-subtitle">${i18n.html(sanitizer, 'chat.conversation.loadingMessages')}</p></div>
        </div>
        <div class="conversation-find-pop-layer" aria-hidden="true"></div>
        ${renderConversationFindSpatialMarkup()}
        <div class="chat-advanced-scroll chat-advanced-scroll--hidden" aria-hidden="true">
        <div class="chat-advanced-scroll-canvas" aria-hidden="true"></div>
        <div class="conversation-find-marks" aria-hidden="true"></div>
        <div class="chat-advanced-scroll-fade chat-advanced-scroll-fade--top" aria-hidden="true"></div>
        <div class="chat-advanced-scroll-fade chat-advanced-scroll-fade--bottom" aria-hidden="true"></div>
        <div class="chat-advanced-scroll-viewport" aria-hidden="true"></div>
        </div>
        </div>
        </div>
        <div class="chat-input-area">
        <div class="chat-previews-container" id="chat-previews-container">
        <div class="tool-approval-preview glass-surface-strong u-hidden" data-presence data-presence-atomic data-presence-morph aria-hidden="true"></div>
        <div class="ask-user-preview glass-surface-strong u-hidden" data-presence data-presence-atomic data-presence-morph aria-hidden="true"></div>
        <div class="secret-prompt-preview glass-surface-strong u-hidden" data-presence data-presence-atomic data-presence-morph aria-hidden="true"></div>
        <div class="voice-recording-preview glass-surface-strong u-hidden" data-presence data-presence-atomic data-presence-morph aria-hidden="true"></div>
        <div class="chat-draft-sizing" aria-hidden="true"><span></span><span></span></div>
        <div class="chat-draft-tray glass-surface-strong u-hidden" data-presence data-presence-atomic data-presence-morph aria-hidden="true"><div class="chat-draft-items"></div></div>
        </div>
        <div class="input-container">
        <input type="file" class="file-upload-input u-hidden" multiple>
        <input type="file" class="folder-upload-input u-hidden" webkitdirectory directory multiple>
        <input type="file" class="u-hidden user-avatar-file-input" accept="image/*">
        <input type="file" class="u-hidden assistant-avatar-file-input" accept="image/*">
	        <div class="chat-input-wrapper glass-surface-strong" data-presence-atomic>
			        ${controls.input}
			        <div class="chat-input-actions chat-input-actions--hydrating">
                ${inputActionsInlineHtml.leading}
                <div class="model-selector model-selector--composer page-header-filter-select" data-chat-model-control="true" data-scope="composer" aria-label="${strings.selectModel}"></div>
			        <div class="chat-composer-skeleton-actions" aria-hidden="true">
			        <span class="chat-composer-skeleton-button"></span>
			        <span class="chat-composer-skeleton-button"></span>
			        </div>
			        <div class="chat-input-actions-inline">
			        ${inputActionsInlineHtml.auxiliary}
			        </div>
			        <div class="chat-mobile-auxiliary-action-slot u-hidden" data-presence data-mobile-auxiliary-action="none"></div>
		        ${controls.send}
		        </div>
	        </div>
        </div>
        </div>
        </div>
        </div>`;
};

export { buildChatMainContainerMarkup, buildComposerControls };
