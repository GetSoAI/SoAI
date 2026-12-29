/* SoAI - Assistant streaming DOM state detection [frontend/assets/ts/features/chat/message/assistantStreamingDomState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { STREAM_SEGMENTS_SELECTOR } from '@features/chat/stream/streamSegmentsMarker.ts';

const ASSISTANT_STREAM_TEXT_SELECTOR = '[data-stream-text="true"]';
const ASSISTANT_TEXT_FRAGMENT_ATTRIBUTE = 'data-assistant-text-fragment';
const ASSISTANT_TEXT_FRAGMENT_SELECTOR = `[${ASSISTANT_TEXT_FRAGMENT_ATTRIBUTE}]`;

const hasStreamingAssistantDom = (root: HTMLElement): boolean => dom.resolve([STREAM_SEGMENTS_SELECTOR, ASSISTANT_STREAM_TEXT_SELECTOR, '[data-stream-text-settled="true"]', '[data-stream-text-tail="true"]'].join(','), root) !== null;

const hasMountedHtmlCodePreview = (root: HTMLElement): boolean => root.isConnected && dom.resolve('iframe.html-code-preview-frame', root) !== null;

const resolveAssistantTextFragment = (element: Element): 'settled' | 'tail' | null => {
    const fragment = element.getAttribute(ASSISTANT_TEXT_FRAGMENT_ATTRIBUTE);
    if (fragment === 'settled' || element.getAttribute('data-stream-text-settled') === 'true') return 'settled';
    if (fragment === 'tail' || element.getAttribute('data-stream-text-tail') === 'true') return 'tail';
    return null;
};

const retainAssistantTextFragments = (root: HTMLElement): void => {
    for (const child of Array.from(root.children)) {
        const fragment = resolveAssistantTextFragment(child);
        if (fragment !== null) child.setAttribute(ASSISTANT_TEXT_FRAGMENT_ATTRIBUTE, fragment);
    }
};

const collectCanonicalStreamingTextChildNodes = (streamText: HTMLElement): ChildNode[] => {
    const nodes: ChildNode[] = [];
    for (const child of Array.from(streamText.childNodes)) {
        if (child instanceof HTMLElement && resolveAssistantTextFragment(child) !== null) {
            nodes.push(...Array.from(child.childNodes));
            continue;
        }
        nodes.push(child);
    }
    return nodes;
};

export { ASSISTANT_STREAM_TEXT_SELECTOR, ASSISTANT_TEXT_FRAGMENT_SELECTOR, collectCanonicalStreamingTextChildNodes, hasMountedHtmlCodePreview, hasStreamingAssistantDom, resolveAssistantTextFragment, retainAssistantTextFragments };
