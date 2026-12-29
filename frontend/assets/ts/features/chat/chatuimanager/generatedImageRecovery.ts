/* SoAI - Generated image card recovery from the saved conversation copy [frontend/assets/ts/features/chat/chatuimanager/generatedImageRecovery.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { hydrateOmittedToolMedia, resolveActivityMessage, toolNeedsMediaHydration, type ToolMediaOwner } from '@features/chat/chatuimanager/toolActivityExpansion.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { IMAGE_WIDGET_CALL_ID_ATTRIBUTE } from '@features/chat/message/messageview/assistantGeneratedImageWidget.ts';

const resolveRecoverableImageOwner = (context: ChatUIManagerContext, image: HTMLImageElement): ToolMediaOwner | null => {
    const widget = image.closest(`[${IMAGE_WIDGET_CALL_ID_ATTRIBUTE}]`);
    const callId = widget?.getAttribute(IMAGE_WIDGET_CALL_ID_ATTRIBUTE)?.trim();
    const owner = widget instanceof HTMLElement && callId ? resolveActivityMessage(context, widget) : null;
    if (owner === null || !callId) return null;
    const resolved = { ...owner, callId };
    return toolNeedsMediaHydration(resolved) ? resolved : null;
};

const recoverGeneratedImage = async (context: ChatUIManagerContext, owner: ToolMediaOwner): Promise<void> => {
    try {
        if (await hydrateOmittedToolMedia(context, owner)) await context.dependencies.renderCurrentConversation();
    } catch (error) {
        errorHandler.warn('ChatUIManager', 'Saved image copy could not be loaded', ensureError(error));
    }
};

const setupGeneratedImageRecovery = (context: ChatUIManagerContext): (() => void) | null => {
    const messagesArea = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES_AREA);
    if (!(messagesArea instanceof HTMLElement)) return null;
    const attemptedImages = new WeakSet<HTMLImageElement>();
    return context.dependencies.runtime.on(
        messagesArea,
        'error',
        (event) => {
            const image = event.target;
            if (!(image instanceof HTMLImageElement) || !image.matches('.assistant-image-widget__image') || attemptedImages.has(image)) return;
            const owner = resolveRecoverableImageOwner(context, image);
            if (owner === null) return;
            const failedSource = image.getAttribute('src');
            attemptedImages.add(image);
            event.stopPropagation();
            terminateHandledPromise(
                recoverGeneratedImage(context, owner).then(() => {
                    if (image.isConnected && image.getAttribute('src') === failedSource) image.dispatchEvent(new Event('error'));
                })
            );
        },
        { capture: true }
    );
};

export { setupGeneratedImageRecovery };
