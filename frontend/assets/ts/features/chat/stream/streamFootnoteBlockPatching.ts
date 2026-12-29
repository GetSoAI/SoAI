/* SoAI - Isolated streamed block updates before footnote sections [frontend/assets/ts/features/chat/stream/streamFootnoteBlockPatching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { prepareStreamingMarkdown } from '@core/richtextrenderer/streamingMarkdownPresentation.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { collectStreamingRichTextRegions, type StreamingRichBlockProjection } from '@core/richtextrenderer/streamingBlockProjection.ts';
import { patchRichTextContent } from '@features/chat/stream/streamRichTextPatching.ts';
import { normalizeStreamingRevealTree } from '@features/chat/stream/streamingTextFadeWrap.ts';

const patchStreamingFootnoteBlock = (tail: HTMLElement, previous: StreamingRichBlockProjection | null, next: StreamingRichBlockProjection, renderBlock: (source: string) => string): HTMLElement | null => {
    if (previous === null || next.mutableStart !== previous.mutableStart || !next.source.startsWith(previous.source) || next.source.length === previous.source.length) return null;
    if (!tail.lastElementChild?.matches('.footnotes-section')) return null;
    const block = tail.lastElementChild.previousElementSibling;
    if (!(block instanceof HTMLElement)) return null;
    const blockStart = collectStreamingRichTextRegions(previous.source).at(-1)?.end ?? 0;
    if (blockStart < previous.mutableStart || blockStart < 2) return null;
    const previousBlock = previous.source.slice(blockStart);
    const nextBlock = next.source.slice(blockStart);
    if (/\[\^|\[\[preview:/u.test(nextBlock) || prepareStreamingMarkdown(nextBlock, true).pendingHeader !== null) return null;
    const parseBlock = (source: string): HTMLElement | null => {
        const fragment = createHtmlFragment({ documentRef: tail.ownerDocument, html: renderBlock(source), context: tail });
        const node = fragment.firstElementChild;
        return fragment.childNodes.length === 1 && node instanceof HTMLElement ? node : null;
    };
    const proof = parseBlock(previousBlock);
    const cloned = block.cloneNode(true);
    if (!(cloned instanceof HTMLElement) || proof === null) return null;
    normalizeStreamingRevealTree(cloned);
    cloned.normalize();
    proof.normalize();
    if (!cloned.isEqualNode(proof)) return null;
    const replacement = parseBlock(nextBlock);
    if (replacement === null || !proof.cloneNode(false).isEqualNode(replacement.cloneNode(false))) return null;
    patchRichTextContent(block, replacement.innerHTML);
    return block;
};

export { patchStreamingFootnoteBlock };
