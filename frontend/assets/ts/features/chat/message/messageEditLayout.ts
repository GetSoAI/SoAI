/* SoAI - Stable user-message edit sizing and motion [frontend/assets/ts/features/chat/message/messageEditLayout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { animatePresenceMorph, isPresenceMorphing, measurePresenceSize, stopPresenceAnimation, type PresenceSize } from '@core/animations/presence/public.ts';
import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { dom } from '@core/dom/dom.ts';

interface MessageEditLayout {
    content: HTMLElement;
    size: PresenceSize;
}

const captureMessageEditLayout = (container: HTMLElement): MessageEditLayout | null => {
    const content = dom.resolve(':scope > .message-content', container);
    if (!(content instanceof HTMLElement)) return null;
    const size = measurePresenceSize(content);
    stopPresenceAnimation(content);
    return size === null ? null : { content, size };
};

const animateMessageEditLayout = (layout: MessageEditLayout | null): PresenceSize | null => {
    if (layout === null) return null;
    const next = measurePresenceSize(layout.content);
    if (next !== null) animatePresenceMorph(layout.content, layout.size, next, { fadeChildren: false, preserveWrapping: true });
    return next;
};

const observeMessageEditLayout = (container: HTMLElement, signal: AbortSignal): void => {
    if (signal.aborted) return;
    const layout = captureMessageEditLayout(container);
    const view = container.ownerDocument.defaultView;
    if (layout === null || !view) return;
    let settledSize = animateMessageEditLayout(layout);
    const targetHeights = new Map<Element, number>();
    const queue = new AnimationFrameRenderQueue<boolean>({
        label: 'MessageEditLayout',
        merge: () => true,
        isDisposed: () => signal.aborted || !container.isConnected,
        render: () => {
            const previous = isPresenceMorphing(layout.content) ? measurePresenceSize(layout.content) : settledSize;
            stopPresenceAnimation(layout.content);
            const next = measurePresenceSize(layout.content);
            settledSize = next;
            if (previous !== null && next !== null) animatePresenceMorph(layout.content, { width: next.width, height: previous.height }, next, { fadeChildren: false, preserveWrapping: true });
        }
    });
    const dispose = (resizeObserver: ResizeObserver): void => {
        resizeObserver.disconnect();
        queue.dispose();
    };
    const observer = new view.ResizeObserver((entries, deliveredObserver) => {
        if (signal.aborted || !container.isConnected) {
            dispose(deliveredObserver);
            return;
        }
        let changed = false;
        for (const entry of entries) {
            if (!(entry.target instanceof HTMLElement)) continue;
            const height = measurePresenceSize(entry.target)?.height ?? 0;
            if (Math.abs(height - (targetHeights.get(entry.target) ?? height)) > 0.5) changed = true;
            targetHeights.set(entry.target, height);
        }
        if (changed) queue.schedule(true);
    });
    for (const target of dom.resolveAll('.message-edit-input, .message-edit-attachment-strip', container)) {
        if (!(target instanceof HTMLElement)) continue;
        targetHeights.set(target, measurePresenceSize(target)?.height ?? 0);
        observer.observe(target);
    }
    signal.addEventListener('abort', () => dispose(observer), { once: true });
};

export { animateMessageEditLayout, captureMessageEditLayout, observeMessageEditLayout };
