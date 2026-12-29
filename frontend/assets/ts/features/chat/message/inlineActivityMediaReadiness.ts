/* SoAI - Inline activity image readiness before expansion [frontend/assets/ts/features/chat/message/inlineActivityMediaReadiness.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';

const pendingMedia = new WeakMap<HTMLElement, AbortController>();

const cancelInlineActivityMediaReadiness = (activity: HTMLElement): void => {
    pendingMedia.get(activity)?.abort();
    pendingMedia.delete(activity);
};

const prepareInlineActivityMediaReadiness = (activity: HTMLElement, ready: () => void): void => {
    cancelInlineActivityMediaReadiness(activity);
    const images = dom.resolveAll(':scope > .inline-activity-details img', activity).filter((element): element is HTMLImageElement => element instanceof HTMLImageElement);
    for (const image of images) image.loading = 'eager';
    const pending = new Set(images.filter((image) => !image.complete));
    if (pending.size === 0) {
        ready();
        return;
    }
    const view = activity.ownerDocument.defaultView;
    if (view === null) {
        ready();
        return;
    }
    const controller = new AbortController();
    pendingMedia.set(activity, controller);
    const finish = (): void => {
        if (pendingMedia.get(activity) !== controller) return;
        cancelInlineActivityMediaReadiness(activity);
        if (activity.isConnected && activity.getAttribute('data-details-open-pending') === 'true') ready();
    };
    const timeout = view.setTimeout(finish, 10_000);
    controller.signal.addEventListener('abort', () => view.clearTimeout(timeout), { once: true });
    for (const image of pending) {
        const settle = (): void => {
            pending.delete(image);
            if (pending.size === 0) finish();
        };
        image.addEventListener('load', settle, { once: true, signal: controller.signal });
        image.addEventListener('error', settle, { once: true, signal: controller.signal });
        if (image.complete) settle();
    }
};

export { cancelInlineActivityMediaReadiness, prepareInlineActivityMediaReadiness };
