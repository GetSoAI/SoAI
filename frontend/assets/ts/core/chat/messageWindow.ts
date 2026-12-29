/* SoAI - Bounded chat history retention [frontend/assets/ts/core/chat/messageWindow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const MAX_RETAINED_WINDOW_MESSAGES = 1000;

const boundRenderMessages = <Message>(messages: Message[], direction: 'before' | 'after' | 'tail' | 'around'): Message[] => {
    if (messages.length <= MAX_RETAINED_WINDOW_MESSAGES) {
        return messages;
    }
    if (direction === 'before') {
        return messages.slice(0, MAX_RETAINED_WINDOW_MESSAGES);
    }
    return messages.slice(messages.length - MAX_RETAINED_WINDOW_MESSAGES);
};

export { MAX_RETAINED_WINDOW_MESSAGES, boundRenderMessages };
