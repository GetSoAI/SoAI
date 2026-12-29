/* SoAI - Responsive user message previews [frontend/assets/ts/pages/chat/controllers/userMessagePreviewController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { animatePresenceMorph, measurePresenceSize, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { requireRootHTMLElement } from '@core/dom/typedElementResolver.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { scrollElementTo } from '@core/scroll.ts';
import { acquireMainTimelineCoordinator, CHAT_ACTIONS, CHAT_SELECTORS, readMessagesAreaVisibleInsets } from '@features/chat/public.ts';

const BODY = '.user-message-body';
const PREVIEW = '.user-message-preview';
const BUTTON = '.toggle-user-message-btn';
const expandedRows = new WeakSet<Element>();

const syncPreview = (row: Element, preview: HTMLElement, button: HTMLElement, overflowing: boolean): void => {
    const expanded = expandedRows.has(row);
    const label = expanded ? i18n.t('common.collapse') : i18n.t('common.expand');
    button.classList.toggle('u-hidden', !overflowing);
    button.setAttribute('aria-expanded', String(expanded));
    button.setAttribute('aria-label', label);
    setTooltipText(button, label);
    if (overflowing && !expanded) preview.setAttribute('data-action', CHAT_ACTIONS.TOGGLE_USER_MESSAGE);
    else preview.removeAttribute('data-action');
    preview.toggleAttribute('data-expanded', expanded);
};

const changeExpansion = (preview: HTMLElement, expanded: boolean, prepareScroll?: () => () => void): void => {
    const row = preview.closest('.chat-message.user');
    const area = preview.closest(CHAT_SELECTORS.MESSAGES_AREA);
    if (!row || !(area instanceof HTMLElement) || expandedRows.has(row) === expanded) return;
    const button = dom.resolve(BUTTON, row);
    if (!(button instanceof HTMLElement) || button.classList.contains('u-hidden')) return;
    const complete = prepareScroll?.();
    const start = area.scrollTop;
    const before = measurePresenceSize(preview);
    stopPresenceAnimation(preview);
    if (expanded) expandedRows.add(row);
    else expandedRows.delete(row);
    syncPreview(row, preview, button, true);
    const after = measurePresenceSize(preview);
    const animation = before && after ? animatePresenceMorph(preview, before, after, { fadeChildren: false, preserveWrapping: true }) : null;
    if (!expanded && before && after) {
        const hiddenAbove = measureLayoutBox(area).top + readMessagesAreaVisibleInsets(area).top - measureLayoutBox(preview).top;
        const distance = Math.min(before.height - after.height, hiddenAbove);
        if (distance > 0) {
            const follow = (): void => {
                if (!preview.isConnected || expandedRows.has(row) || animation?.playState === 'idle') return;
                const change = before.height - measureLayoutBox(preview).height;
                scrollElementTo(area, { top: start - Math.min(distance, change), behavior: 'instant' });
                if (animation && animation.playState !== 'finished') area.ownerDocument.defaultView?.requestAnimationFrame(follow);
            };
            follow();
        }
    }
    if (complete) {
        if (animation) {
            animation.addEventListener('finish', complete, { once: true });
            animation.addEventListener('cancel', complete, { once: true });
        } else complete();
    }
};

export const toggleUserMessage = (element: HTMLElement, event: Event, prepareScroll: () => () => void): void => {
    if (element.matches(PREVIEW)) {
        const target = event.target;
        if (!(target instanceof Element)) return;
        const control = target.closest('a,button,input,textarea,select,summary,[tabindex],[contenteditable]');
        const role = target.closest('[role]');
        if (element.contains(control) || (role?.role === 'button' && element.contains(role))) return;
        const selection = element.ownerDocument.getSelection();
        if (selection && !selection.isCollapsed && selection.containsNode(element, true)) return;
        changeExpansion(element, true, prepareScroll);
        return;
    }
    const row = element.closest('.chat-message.user');
    if (!row) return;
    const preview = dom.resolve(PREVIEW, row);
    if (preview instanceof HTMLElement) changeExpansion(preview, !expandedRows.has(row), prepareScroll);
};

export const expandUserMessageForMatch = (range: Range, signal: AbortSignal): Promise<void> | null => {
    const preview = range.startContainer.parentElement?.closest(PREVIEW);
    if (!(preview instanceof HTMLElement)) return null;
    changeExpansion(preview, true);
    return waitForElementAnimations(preview, { signal, ensureStarted: false });
};

export const observeUserMessagePreviews = (area: HTMLElement, owner: PresentationOwner, signal: AbortSignal): void => {
    const messages = requireRootHTMLElement(area, CHAT_SELECTORS.MESSAGES, 'User message previews');
    const coordinator = acquireMainTimelineCoordinator(area, messages, owner);
    const observed = new Map<Element, { stop: () => void; overflowing: boolean | null }>();
    const observe = (body: Element): void => {
        if (!observed.has(body)) observed.set(body, { stop: coordinator.observeResize(body), overflowing: null });
    };
    for (const body of dom.resolveAll(BODY, messages)) observe(body);
    const stopResizing = coordinator.subscribeResize((entries) => {
        const changes: (() => void)[] = [];
        for (const entry of entries) {
            const body = entry.target;
            const observation = observed.get(body);
            if (!observation || !entry.contentRect.width) continue;
            const preview = body.parentElement;
            const row = body.closest('.chat-message.user');
            if (!preview || !row) continue;
            const limit = Number.parseFloat(getComputedStyleStrict(preview).getPropertyValue('--user-message-limit'));
            const overflowing = entry.contentRect.height > limit + 0.5;
            if (observation.overflowing === overflowing) continue;
            observation.overflowing = overflowing;
            const button = dom.resolve(BUTTON, row);
            if (button instanceof HTMLElement) changes.push(() => syncPreview(row, preview, button, overflowing));
        }
        for (const apply of changes) apply();
    });
    const stopWatching = coordinator.subscribeMutations((records) => {
        for (const record of records) {
            if (record.type !== 'childList' || !(record.target instanceof Element)) continue;
            if (record.target !== messages && !record.target.closest('.chat-message.user')) continue;
            for (const node of record.removedNodes) {
                if (!(node instanceof Element)) continue;
                for (const body of node.matches(BODY) ? [node] : dom.resolveAll(BODY, node)) {
                    observed.get(body)?.stop();
                    observed.delete(body);
                }
            }
            for (const node of record.addedNodes) {
                if (!(node instanceof Element) || !messages.contains(node)) continue;
                for (const body of node.matches(BODY) ? [node] : dom.resolveAll(BODY, node)) observe(body);
                const row = node.closest('.chat-message.user');
                if (!row || (!node.matches(BUTTON) && !dom.resolve(BUTTON, node))) continue;
                const body = dom.resolve(BODY, row);
                const button = dom.resolve(BUTTON, row);
                if (body?.parentElement && button instanceof HTMLElement && observed.get(body)?.overflowing) syncPreview(row, body.parentElement, button, true);
            }
        }
    });
    messages.addEventListener(
        'focusin',
        (event) => {
            if (!(event.target instanceof Element)) return;
            const preview = event.target.closest(PREVIEW);
            if (!(preview instanceof HTMLElement) || !preview.hasAttribute('data-action')) return;
            const fade = Number.parseFloat(getComputedStyleStrict(preview).getPropertyValue('--user-message-fade'));
            if (measureLayoutBox(event.target).bottom > measureLayoutBox(preview).bottom - fade) changeExpansion(preview, true);
        },
        { signal }
    );
    signal.addEventListener(
        'abort',
        () => {
            stopWatching();
            stopResizing();
            for (const observation of observed.values()) observation.stop();
            observed.clear();
            coordinator.release();
        },
        { once: true }
    );
};
