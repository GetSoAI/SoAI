/* SoAI - Chat route construction [frontend/assets/ts/core/chat/chatRoutes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parseConversationId } from '@core/chat/conversationIdentifier.ts';
import { encodeSegment } from '@core/identifiers.ts';
import { isString } from '@core/typeGuards.ts';
import { toTrimmedString } from '@core/normalize.ts';

const CHAT_BASE_ROUTE = 'chat';
const CHAT_ACTION_NEW_CONVERSATION = 'new-conversation';
const CHAT_ACTION_BROWSE_CONVERSATIONS = 'browse-conversations';

type ChatRouteAction = typeof CHAT_ACTION_NEW_CONVERSATION | typeof CHAT_ACTION_BROWSE_CONVERSATIONS;

const buildChatBaseRoute = (): 'chat' => CHAT_BASE_ROUTE;

const buildChatActionRoute = (action: ChatRouteAction): string => `${CHAT_BASE_ROUTE}?action=${action}`;

const buildChatConversationRoute = (conversationId: string): string => {
    const normalizedConversationId = toTrimmedString(conversationId);
    if (!normalizedConversationId) {
        throw new Error('Chat conversation route requires a non-empty conversation id');
    }
    return `${CHAT_BASE_ROUTE}/conversation/${encodeSegment(normalizedConversationId)}`;
};

const readConversationIdFromRouteParameters = (parameters: Record<string, string>): string | null => {
    const conversationIdValue = parameters['conversationId'];
    if (!isString(conversationIdValue)) {
        return null;
    }
    const normalizedConversationId = toTrimmedString(conversationIdValue);
    return normalizedConversationId ? normalizedConversationId : null;
};

const buildPeopleRoute = (threadId: string): string => {
    if (parseConversationId(threadId) !== threadId) throw new Error('Invalid People chat identity.');
    return `${CHAT_BASE_ROUTE}/people/${encodeSegment(threadId)}`;
};

export { CHAT_ACTION_BROWSE_CONVERSATIONS, CHAT_ACTION_NEW_CONVERSATION, buildPeopleRoute, buildChatActionRoute, buildChatBaseRoute, buildChatConversationRoute, readConversationIdFromRouteParameters };
export type { ChatRouteAction };
