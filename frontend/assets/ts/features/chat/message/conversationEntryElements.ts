/* SoAI - Conversation transcript entry DOM selection [frontend/assets/ts/features/chat/message/conversationEntryElements.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const CHAT_MESSAGE_CLASS = 'chat-message';
const CHAT_COMPARISON_TURN_CLASS = 'chat-comparison-turn';

const isConversationEntryElement = (element: Element): element is HTMLElement => element instanceof HTMLElement && (element.classList.contains(CHAT_MESSAGE_CLASS) || element.classList.contains(CHAT_COMPARISON_TURN_CLASS));

const resolveConversationEntryElements = (container: Element): HTMLElement[] => Array.from(container.children).filter(isConversationEntryElement);

export { isConversationEntryElement, resolveConversationEntryElements };
