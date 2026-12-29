/* SoAI - Chat page action handlers [frontend/assets/ts/pages/chat/controllers/actionhandlers/chatActionHandlers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_ACTIONS, type ChatActionId } from '@features/chat/public.ts';
import { createChatAskUserActionHandlers } from '@pages/chat/controllers/actionhandlers/chatAskUserActionHandlers.ts';
import { createChatSecretPromptActionHandlers } from '@pages/chat/controllers/actionhandlers/chatSecretPromptActionHandlersController.ts';
import { createChatMultimediaDownloadHandler } from '@pages/chat/controllers/actionhandlers/chatMultimediaDownloadActionController.ts';
import { createChatMessageActionHandlers } from '@pages/chat/controllers/actionhandlers/chatMessageActionHandlers.ts';
import { createChatMarkdownTableActionHandlers } from '@pages/chat/controllers/actionhandlers/chatMarkdownTableActionController.ts';
import { createChatToolApprovalActionHandlers } from '@pages/chat/controllers/actionhandlers/toolapproval/actions.ts';
import { createChatAgentActionHandlers } from '@pages/chat/controllers/actionhandlers/core/agentActionHandlers.ts';
import { createChatComposerActionHandlers } from '@pages/chat/controllers/actionhandlers/core/composerActionHandlers.ts';
import type { ChatActionHandler, ChatActionHandlersHost } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';
import { createChatConversationListActionHandlers } from '@pages/chat/controllers/actionhandlers/core/conversationListActionHandlers.ts';
import { createChatShellActionHandlers } from '@pages/chat/controllers/actionhandlers/core/shellActionHandlers.ts';

const createChatActionHandlers = (host: ChatActionHandlersHost): Record<ChatActionId, ChatActionHandler> => ({
    [CHAT_ACTIONS.FIND_OPEN]: () => host.presentation.find(CHAT_ACTIONS.FIND_OPEN),
    [CHAT_ACTIONS.FIND_CLOSE]: () => host.presentation.find(CHAT_ACTIONS.FIND_CLOSE),
    [CHAT_ACTIONS.FIND_PREVIOUS]: () => host.presentation.find(CHAT_ACTIONS.FIND_PREVIOUS),
    [CHAT_ACTIONS.FIND_NEXT]: () => host.presentation.find(CHAT_ACTIONS.FIND_NEXT),
    [CHAT_ACTIONS.FIND_RETRY]: () => host.presentation.find(CHAT_ACTIONS.FIND_RETRY),
    ...createChatShellActionHandlers(host),
    ...createChatComposerActionHandlers(host),
    ...createChatConversationListActionHandlers(host),
    [CHAT_ACTIONS.COMPARISON_PREV]: (actionElement: HTMLElement): void => host.presentation.handleComparisonNavigation(actionElement),
    [CHAT_ACTIONS.COMPARISON_NEXT]: (actionElement: HTMLElement): void => host.presentation.handleComparisonNavigation(actionElement),
    [CHAT_ACTIONS.MODEL_CONTROL_TOGGLE_MENU]: (actionElement: HTMLElement): void => host.presentation.handleModelControlAction(actionElement),
    [CHAT_ACTIONS.MODEL_CONTROL_SELECT_MODEL]: (actionElement: HTMLElement): void => host.presentation.handleModelControlAction(actionElement),
    [CHAT_ACTIONS.MODEL_CONTROL_RECIPIENT]: (actionElement: HTMLElement): void => host.presentation.handleModelControlAction(actionElement),
    [CHAT_ACTIONS.MODEL_CONTROL_ADD_MODEL]: (actionElement: HTMLElement): void => host.presentation.handleModelControlAction(actionElement),
    [CHAT_ACTIONS.MODEL_CONTROL_REMOVE_MODEL]: (actionElement: HTMLElement): void => host.presentation.handleModelControlAction(actionElement),
    [CHAT_ACTIONS.DOWNLOAD_MULTIMEDIA]: createChatMultimediaDownloadHandler(host),
    [CHAT_ACTIONS.OPEN_MULTIMEDIA_SOURCE]: (actionElement: HTMLElement, event: Event): void => host.presentation.dispatchMessageAction(actionElement, CHAT_ACTIONS.OPEN_MULTIMEDIA_SOURCE, event),
    ...createChatAgentActionHandlers(host),
    ...createChatMarkdownTableActionHandlers(),
    ...createChatMessageActionHandlers(host),
    ...createChatAskUserActionHandlers(host),
    ...createChatSecretPromptActionHandlers(host),
    ...createChatToolApprovalActionHandlers(host)
});

export { createChatActionHandlers };
