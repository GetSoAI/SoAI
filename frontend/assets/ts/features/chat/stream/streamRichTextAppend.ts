/* SoAI - Canonical proof for preserving streamed text appends [frontend/assets/ts/features/chat/stream/streamRichTextAppend.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { collectTextNodes } from '@core/dom/textNodes.ts';
import { haveEqualChildNodes } from '@core/dom/patching.ts';
import { appendWordGroupNode, isInsideSkippedAncestor, markStreamingTextContinuation, normalizeStreamingRevealTree, releaseStreamingTextContinuation, STREAM_WORD_CONTINUATION_SELECTOR } from '@features/chat/stream/streamingTextFadeWrap.ts';
import { getGraphemeSegmenter } from '@features/chat/stream/streamRevealPreparation.ts';

const appendVerifiedRevealText = (target: HTMLElement, source: HTMLElement): boolean => {
    const previousBlock = target.lastElementChild;
    const nextBlock = source.lastElementChild;
    if (previousBlock?.matches('pre, .message-code-block') && nextBlock?.matches('pre, .message-code-block') && previousBlock.textContent !== nextBlock.textContent) return false;
    const previousText = target.textContent ?? '';
    const nextText = source.textContent ?? '';
    if (previousText !== nextText && (!previousText || !nextText.startsWith(previousText))) return false;
    const cloned = target.cloneNode(true);
    if (!(cloned instanceof HTMLElement)) throw new Error('Streaming append proof did not clone its element');
    const liveElements = [target, ...dom.resolveAll('*', target)];
    const clonedElements = [cloned, ...dom.resolveAll('*', cloned)];
    const liveByClone = new Map<Element, Element>();
    for (let index = 0; index < clonedElements.length; index += 1) {
        const element = clonedElements[index];
        const live = liveElements[index];
        if (element && live) liveByClone.set(element, live);
    }
    normalizeStreamingRevealTree(cloned);
    cloned.normalize();
    if (haveEqualChildNodes(cloned, source)) return true;
    if (previousText === nextText) return false;
    const tail = collectTextNodes(cloned).at(-1);
    const markers = dom.resolveAll(STREAM_WORD_CONTINUATION_SELECTOR, target);
    const marker = markers[0];
    const liveTail = collectTextNodes(target).at(-1);
    if (!tail || !liveTail) return false;
    const appendText = nextText.slice(previousText.length);
    const boundary = getGraphemeSegmenter().segment(nextText).containing(previousText.length);
    if (boundary && boundary.index < previousText.length) return false;
    let parent: Node | null = null;
    if (!isInsideSkippedAncestor(tail) && markers.length === 1 && marker instanceof HTMLElement && marker.tagName === 'SPAN' && marker.contains(liveTail) && marker.parentNode) {
        tail.appendData(appendText);
        if (haveEqualChildNodes(cloned, source)) parent = marker.parentNode;
        else tail.deleteData(tail.length - appendText.length, appendText.length);
    }
    if (parent === null) {
        let candidate = tail.parentElement;
        while (candidate) {
            const proofText = cloned.ownerDocument.createTextNode(appendText);
            candidate.appendChild(proofText);
            const proven = !isInsideSkippedAncestor(proofText) && haveEqualChildNodes(cloned, source);
            proofText.remove();
            const live = liveByClone.get(candidate);
            if (proven && live) {
                parent = live;
                break;
            }
            if (candidate === cloned) break;
            candidate = candidate.parentElement;
        }
    }
    if (parent === null) return false;
    const fragment = target.ownerDocument.createDocumentFragment();
    appendWordGroupNode(fragment, target.ownerDocument, appendText);
    releaseStreamingTextContinuation(target);
    parent.appendChild(fragment);
    markStreamingTextContinuation(target);
    return true;
};

export { appendVerifiedRevealText };
