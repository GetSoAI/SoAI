/* SoAI - Inline continuation patching for streaming rich text tails [frontend/assets/ts/features/chat/stream/streamRichTextTailContinuation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveAll } from '@core/dom/dom.ts';
import { prefersReducedMotion } from '@core/animations/prefersReducedMotion.ts';
import { prepareStreamingMarkdown } from '@core/richtextrenderer/streamingMarkdownPresentation.ts';
import { projectStreamingRichTextBlocks, resolveStreamingMutableRenderSource, streamingTextHasDeferredReferences } from '@core/richtextrenderer/streamingBlockProjection.ts';
import { isTableRowStartLine } from '@core/richtextrenderer/richTextBlockSyntax.ts';
import { appendWordGroupNode, releaseStreamingContinuation, splitTextIntoWordGroups, STREAM_WORD_CONTINUATION_ATTRIBUTE, STREAM_WORD_CONTINUATION_SELECTOR } from '@features/chat/stream/streamingTextFadeWrap.ts';
const TAIL_OWNER_SELECTOR = 'a, img, pre, code, .message-code-block, .markdown-table-scroll, table, .mermaid-container, .chat-inline-media-card[data-inline-media-card="1"]';

type StreamingPlainTextTailPatchResult = {
    patched: boolean;
    updated: boolean;
};

const isUnsafeContinuationTail = (element: HTMLElement): boolean => {
    if (element.matches(TAIL_OWNER_SELECTOR)) {
        return true;
    }
    return element.closest(TAIL_OWNER_SELECTOR) !== null;
};

const collectTailMarkers = (root: HTMLElement): HTMLElement[] => {
    const markers: HTMLElement[] = [];
    for (const candidate of resolveAll(STREAM_WORD_CONTINUATION_SELECTOR, root)) {
        if (candidate instanceof HTMLElement) {
            markers.push(candidate);
        }
    }
    return markers;
};

const resolveInlineContinuationTail = (settled: HTMLElement): HTMLElement | null => {
    const markers = collectTailMarkers(settled);
    if (markers.length !== 1) {
        return null;
    }
    const marker = markers[0];
    return marker?.tagName.toLowerCase() === 'span' && !isUnsafeContinuationTail(marker) ? marker : null;
};

const resolveStreamingTailContinuation = (tail: HTMLElement, source: string): HTMLElement | null => {
    const marker = resolveInlineContinuationTail(tail);
    if (marker === null) return null;
    if (tail.lastElementChild?.matches('.footnotes-section')) {
        if (tail.lastElementChild.previousElementSibling?.tagName !== 'P') return null;
        const paragraph = source.slice(source.lastIndexOf('\n\n') + 2);
        if (!projectStreamingRichTextBlocks(paragraph).plainTextAppendSafe) return null;
        source = paragraph;
    }
    const text = marker.textContent ?? '';
    if (text.length === 0 || marker.closest('blockquote') !== null || !source.endsWith(text) || source.endsWith('\\') || source.endsWith('`') || isTableRowStartLine(source.slice(source.lastIndexOf('\n') + 1)) || resolveStreamingMutableRenderSource(source) !== source || streamingTextHasDeferredReferences(source)) return null;
    const presentation = prepareStreamingMarkdown(source, false);
    return presentation.pendingHeader === null && presentation.source === source ? marker : null;
};

const appendStreamingTailText = (target: HTMLElement, appendText: string): void => {
    const parent = target.parentNode;
    if (parent === null) {
        throw new Error('Streaming text continuation target must be attached');
    }
    const groups = splitTextIntoWordGroups(appendText);
    let groupIndex = 0;
    if (!/\s$/u.test(target.textContent ?? '') && groups.length > 0) {
        const continuation = groups[0] ?? '';
        const trailingNode = target.lastChild;
        if (trailingNode instanceof Text) {
            trailingNode.appendData(continuation);
        } else {
            target.appendChild(target.ownerDocument.createTextNode(continuation));
        }
        groupIndex = 1;
    }
    const doc = target.ownerDocument;
    const fragment = doc.createDocumentFragment();
    let nextContinuation: HTMLElement | null = null;
    if (groupIndex < groups.length && !prefersReducedMotion(target)) {
        nextContinuation = appendWordGroupNode(fragment, doc, groups.slice(groupIndex).join(''));
        groupIndex = groups.length;
    }
    for (; groupIndex < groups.length; groupIndex += 1) {
        const group = groups[groupIndex] ?? '';
        if (groupIndex === groups.length - 1 && group.trim().length > 0) {
            nextContinuation = doc.createElement('span');
            nextContinuation.textContent = group;
            fragment.appendChild(nextContinuation);
        } else {
            fragment.appendChild(doc.createTextNode(group));
        }
    }
    nextContinuation?.setAttribute(STREAM_WORD_CONTINUATION_ATTRIBUTE, 'true');
    parent.appendChild(fragment);
    if (nextContinuation !== null) {
        releaseStreamingContinuation(target);
    }
};

const patchStreamingPlainTextContinuation = (inputArguments: { tail: HTMLElement; appendText: string }): StreamingPlainTextTailPatchResult => {
    if (!inputArguments.appendText) {
        return { patched: true, updated: false };
    }
    const continuationTail = resolveInlineContinuationTail(inputArguments.tail);
    if (continuationTail === null) {
        return { patched: false, updated: false };
    }
    appendStreamingTailText(continuationTail, inputArguments.appendText);
    return { patched: true, updated: true };
};

export { appendStreamingTailText, resolveStreamingTailContinuation, patchStreamingPlainTextContinuation, TAIL_OWNER_SELECTOR };
export type { StreamingPlainTextTailPatchResult };
