/* SoAI - Inline tool disclosure markup and presence motion [frontend/assets/ts/features/chat/message/inlineToolDisclosure.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { scrollElementToScrollerCenter } from '@core/scroll.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

const boundDisclosures = new WeakSet<HTMLDetailsElement>();

const renderInlineToolDisclosure = (host: ChatMessageRenderHost, key: string, className: string, label: string, body: string, warning: string = ''): string => {
    const warningText = warning ? host.escapeAttribute(warning) : '';
    const warningClass = warningText ? ' u-text-status-orange' : '';
    const warningAttributes = warningText ? ` data-tooltip="${warningText}" aria-description="${warningText}"` : '';
    return `<details class="inline-tool-disclosure ${className}" data-tool-disclosure-key="${host.escapeAttribute(key)}"><summary class="inline-tool-disclosure-toggle${warningClass}" aria-expanded="false"${warningAttributes}>${host.escapeHtml(label)}</summary><div class="inline-tool-disclosure-viewport"><div class="inline-tool-disclosure-body" data-presence data-presence-atomic>${body}</div></div></details>`;
};

const resolveDisclosureSummary = (disclosure: HTMLDetailsElement): HTMLElement | null => {
    const summary = dom.resolve(':scope > .inline-tool-disclosure-toggle', disclosure);
    return summary instanceof HTMLElement ? summary : null;
};

const resolveDisclosureBody = (disclosure: HTMLDetailsElement): HTMLElement | null => {
    const body = dom.resolve(':scope > .inline-tool-disclosure-viewport > .inline-tool-disclosure-body', disclosure);
    return body instanceof HTMLElement ? body : null;
};

const bindInlineToolDisclosures = (root: HTMLElement): void => {
    for (const disclosure of dom.resolveAll('.inline-tool-disclosure', root)) {
        if (!(disclosure instanceof HTMLDetailsElement) || boundDisclosures.has(disclosure)) continue;
        disclosure.addEventListener('click', (event) => {
            const summary = resolveDisclosureSummary(disclosure);
            if (summary === null || !(event.target instanceof Node) || !summary.contains(event.target)) return;
            const body = resolveDisclosureBody(disclosure);
            if (body === null) return;
            event.preventDefault();
            const expanded = summary.getAttribute('aria-expanded') !== 'true';
            summary.setAttribute('aria-expanded', String(expanded));
            if (expanded) {
                disclosure.open = true;
                const animation = prepareEnterWithPresence(body, true)();
                const scroller = summary.closest('.inline-activity-details');
                if (scroller instanceof HTMLElement) {
                    if (scroller.scrollHeight > scroller.clientHeight) scrollElementToScrollerCenter(scroller, summary);
                    else
                        animation?.addEventListener(
                            'finish',
                            () => {
                                if (scroller.isConnected && scroller.contains(summary) && summary.getAttribute('aria-expanded') === 'true' && scroller.scrollHeight > scroller.clientHeight) scrollElementToScrollerCenter(scroller, summary);
                            },
                            { once: true }
                        );
                }
            } else {
                exitWithPresence(body, null, () => {
                    if (!disclosure.contains(body) || resolveDisclosureSummary(disclosure)?.getAttribute('aria-expanded') !== 'false') return;
                    disclosure.open = false;
                });
            }
        });
        boundDisclosures.add(disclosure);
    }
};

const preserveInlineToolDisclosures = (existing: HTMLElement, created: HTMLElement): void => {
    const openKeys = new Set<string>();
    for (const disclosure of dom.resolveAll('.inline-tool-disclosure', existing)) {
        if (!(disclosure instanceof HTMLDetailsElement) || disclosure.closest('.inline-activity-details') !== existing) continue;
        const key = disclosure.dataset['toolDisclosureKey'];
        if (key !== undefined && resolveDisclosureSummary(disclosure)?.getAttribute('aria-expanded') === 'true') openKeys.add(key);
    }
    if (openKeys.size === 0) return;
    for (const disclosure of dom.resolveAll('.inline-tool-disclosure', created)) {
        if (!(disclosure instanceof HTMLDetailsElement) || disclosure.closest('.inline-activity-details') !== created) continue;
        const key = disclosure.dataset['toolDisclosureKey'];
        if (key === undefined || !openKeys.has(key)) continue;
        disclosure.open = true;
        resolveDisclosureSummary(disclosure)?.setAttribute('aria-expanded', 'true');
    }
};

export { bindInlineToolDisclosures, preserveInlineToolDisclosures, renderInlineToolDisclosure, resolveDisclosureBody, resolveDisclosureSummary };
