/* SoAI - Stable streaming reveal ranges for canonical markup [frontend/assets/ts/features/chat/stream/streamRevealPreparation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collectTextNodes } from '@core/dom/textNodes.ts';
import { matchUnchangedCharacters } from '@core/dom/textAlignment.ts';
import { prefersReducedMotion } from '@core/animations/prefersReducedMotion.ts';
import { appendWordGroupNode, isInsideSkippedAncestor, normalizeStreamingRevealTree } from '@features/chat/stream/streamingTextFadeWrap.ts';
import { captureStreamingRevealState, restoreRevealProgress, revealEpochAttribute, streamingRevealTimeMs, type RevealEpochRange } from '@features/chat/stream/streamRevealProgress.ts';

type RevealSubtrees = { roots: readonly HTMLElement[]; textOffset: number };

const findNextRevealRange = (ranges: readonly RevealEpochRange[], offset: number): RevealEpochRange | undefined => {
    let start = 0;
    let end = ranges.length;
    while (start < end) {
        const middle = Math.floor((start + end) / 2);
        const range = ranges[middle];
        if (range && range.end <= offset) start = middle + 1;
        else end = middle;
    }
    return ranges[start];
};

let graphemeSegmenter: Intl.Segmenter | undefined;
const getGraphemeSegmenter = (): Intl.Segmenter => (graphemeSegmenter ??= new Intl.Segmenter(undefined, { granularity: 'grapheme' }));

const prepareStreamingReveals = (source: HTMLElement, previous: ReturnType<typeof captureStreamingRevealState>, subtrees?: RevealSubtrees): void => {
    const textOffset = subtrees?.textOffset ?? 0;
    const matches = matchUnchangedCharacters(previous.text.slice(textOffset), (source.textContent ?? '').slice(textOffset));
    const now = streamingRevealTimeMs(source);
    let offset = 0;
    const textNodes = subtrees ? subtrees.roots.flatMap((root) => collectTextNodes(root)) : collectTextNodes(source);
    for (const node of textNodes) {
        const firstOffset = offset;
        offset += node.length;
        const matchedLength = firstOffset < matches.prefixLength ? Math.min(node.length, matches.prefixLength - firstOffset) : firstOffset >= matches.suffixStart ? node.length : 0;
        const previousStart = matchedLength > 0 ? matches.get(firstOffset) : undefined;
        let settledLength = 0;
        if (previousStart !== undefined) {
            const start = previousStart + textOffset;
            const active = findNextRevealRange(previous.ranges, start);
            settledLength = active === undefined ? matchedLength : Math.min(matchedLength, Math.max(0, active.start - start));
        }
        if (settledLength === node.length) continue;
        if (isInsideSkippedAncestor(node)) continue;
        const segmenter = getGraphemeSegmenter();
        const startOffset = settledLength === 0 ? 0 : (segmenter.segment(node.data).containing(settledLength)?.index ?? 0);
        const data = node.data.slice(startOffset);
        const epochs: (number | null)[] = [];
        for (const grapheme of segmenter.segment(data)) {
            let epoch: number | null = now;
            for (let localOffset = grapheme.index; localOffset < grapheme.index + grapheme.segment.length; localOffset += 1) {
                const matchedOffset = matches.get(firstOffset + startOffset + localOffset);
                if (matchedOffset !== undefined) {
                    const previousOffset = textOffset + matchedOffset;
                    const active = findNextRevealRange(previous.ranges, previousOffset);
                    epoch = active && active.start <= previousOffset ? active.epoch : null;
                    break;
                }
            }
            for (let localOffset = grapheme.index; localOffset < grapheme.index + grapheme.segment.length; localOffset += 1) epochs[localOffset] = epoch;
        }
        for (let localOffset = startOffset === 0 ? 1 : 0; localOffset < data.length; localOffset += 1) if (/\s/.test(data.charAt(localOffset))) epochs[localOffset] = epochs[localOffset - 1] ?? null;
        if (epochs.every((epoch) => epoch === null)) continue;
        const fragment = node.ownerDocument.createDocumentFragment();
        if (startOffset > 0 && epochs[0] !== null) fragment.appendChild(node.ownerDocument.createTextNode(node.data.slice(0, startOffset)));
        let start = 0;
        while (start < data.length) {
            const epoch = epochs[start] ?? null;
            let end = start + 1;
            while (end < data.length) {
                const nextEpoch = epochs[end] ?? null;
                if (nextEpoch !== epoch) break;
                end += 1;
            }
            const value = node.data.slice(start === 0 && epoch === null ? 0 : startOffset + start, startOffset + end);
            if (epoch === null) fragment.appendChild(node.ownerDocument.createTextNode(value));
            else {
                const span = appendWordGroupNode(fragment, node.ownerDocument, value);
                if (epoch !== now || previous.hasRevealOwners) span?.setAttribute(revealEpochAttribute, String(epoch));
            }
            start = end;
        }
        node.replaceWith(fragment);
    }
};

const restoreStreamingRevealState = (root: HTMLElement, previous: ReturnType<typeof captureStreamingRevealState>, subtrees?: RevealSubtrees): void => {
    const roots = subtrees?.roots ?? [root];
    for (const subtree of roots) normalizeStreamingRevealTree(subtree);
    if (!prefersReducedMotion(root)) prepareStreamingReveals(root, previous, subtrees);
    for (const subtree of roots) restoreRevealProgress(subtree);
};

export { getGraphemeSegmenter, prepareStreamingReveals, restoreStreamingRevealState };
