/* SoAI - Streaming rich text region rendering for active chat message text [frontend/assets/ts/features/chat/stream/streamRichTextRegionRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { applyKeyedScrollableState, readKeyedScrollableState } from '@features/chat/stream/streamScrollableState.ts';
import { patchStreamingFootnoteBlock } from '@features/chat/stream/streamFootnoteBlockPatching.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { captureTextSelection, restoreTextSelection } from '@core/dom/textSelection.ts';
import { collectInlineMediaCardPreservation, discardInlineMediaCardsFromPreservation, restoreInlineMediaCardsFromPreservation, type InlineMediaCardPreservation } from '@features/chat/message/assistantInlineMediaCardPreservation.ts';
import { hasInlineMediaCards } from '@features/chat/message/enhancers/inlineMultimediaCardQueries.ts';
import { projectStreamingRichTextBlocks, resolveStreamingMutableRenderSource, resolveStreamingMutableSource, type StreamingRichBlock, type StreamingRichBlockProjection } from '@core/richtextrenderer/streamingBlockProjection.ts';
import { collectMatchingElements } from '@features/chat/stream/streamDomQueries.ts';
import type { RenderedStreamingBlockRecord, StreamingElementCache } from '@features/chat/stream/streamDomCache.ts';
import type { StreamMessageManager } from '@features/chat/stream/streamMessageRenderingContracts.ts';
import { patchRichTextContent } from '@features/chat/stream/streamRichTextPatching.ts';
import { captureStreamingRevealState, moveStreamingNodes } from '@features/chat/stream/streamRevealProgress.ts';
import { restoreStreamingRevealState } from '@features/chat/stream/streamRevealPreparation.ts';
import { dom } from '@core/dom/dom.ts';
import { cancelPendingMarkdownHeader, resolveStreamingHeaderPresentation } from '@features/chat/stream/streamPendingMarkdownHeader.ts';
import type { StreamingMarkdownPresentationOptions } from '@core/richtextrenderer/streamingMarkdownPresentation.ts';
import { STREAM_WORD_CLASS, STREAM_WORD_CONTINUATION_SELECTOR } from '@features/chat/stream/streamingTextFadeWrap.ts';

type StreamingRegionRenderArguments = {
    cached: StreamingElementCache;
    messageManager: StreamMessageManager;
    source: string;
    verifiedAppend: boolean;
};

type StreamingRegionRenderResult = {
    updated: boolean;
    postRenderTargets: HTMLElement[];
};

const STREAMING_BOX_SELECTOR = '.message-code-block > pre, .markdown-table-scroll, blockquote';

const collectStreamingBoxes = (roots: readonly Element[]): HTMLElement[] => roots.flatMap((root) => collectMatchingElements(root, STREAMING_BOX_SELECTOR));

const enterNewStreamingBoxes = (roots: readonly Element[], previousBoxes: readonly HTMLElement[]): void => {
    const starts = collectStreamingBoxes(roots)
        .filter((box) => !previousBoxes.includes(box))
        .map((box) => prepareEnterWithPresence(box, true, true));
    for (const start of starts) start();
};

const renderMutableMarkdownSource = (source: string, messageManager: StreamMessageManager, options: StreamingMarkdownPresentationOptions): string => {
    const renderSource = resolveStreamingMutableRenderSource(source);
    if (!renderSource.trim()) {
        options.onPendingHeader(null);
        return '';
    }
    return messageManager.renderStreamingMarkdownContent(renderSource, options);
};

const parseRenderedBlock = (container: HTMLElement, block: StreamingRichBlock, markup: string, preservation: InlineMediaCardPreservation | null): RenderedStreamingBlockRecord => {
    const fragment = createHtmlFragment({
        documentRef: container.ownerDocument,
        html: markup,
        context: container
    });
    if (fragment.children.length === 0 || Array.from(fragment.childNodes).some((node) => node.nodeType === Node.TEXT_NODE && node.textContent?.trim())) {
        throw new Error('Streaming rich-text immutable block did not produce canonical element children');
    }
    const holder = container.ownerDocument.createElement('div');
    holder.appendChild(fragment);
    if (preservation !== null) {
        restoreInlineMediaCardsFromPreservation(holder, preservation);
    }
    const nodes = Array.from(holder.children).filter((element): element is HTMLElement => element instanceof HTMLElement);
    container.append(...Array.from(holder.childNodes));
    return {
        ...block,
        nodes
    };
};

const incrementalCacheIsValid = (cached: StreamingElementCache, settled: HTMLElement, tail: HTMLElement): boolean => {
    const streamText = cached.streamText;
    if (!(streamText instanceof HTMLElement) || settled.parentElement !== streamText || tail.parentElement !== streamText || settled === tail || settled.childElementCount !== cached.renderedRichNodeCount) {
        return false;
    }
    const firstNode = cached.renderedRichBlocks[0]?.nodes[0] ?? null;
    const lastRecord = cached.renderedRichBlocks.at(-1);
    const lastNode = lastRecord?.nodes.at(-1) ?? null;
    return (firstNode === null || firstNode.parentElement === settled) && (lastNode === null || lastNode.parentElement === settled);
};

const cacheIsValid = (cached: StreamingElementCache, settled: HTMLElement): boolean => {
    const streamText = cached.streamText;
    const tail = cached.streamTextTail;
    if (!(streamText instanceof HTMLElement) || !(tail instanceof HTMLElement) || settled.parentElement !== streamText || tail.parentElement !== streamText || settled === tail) {
        return false;
    }
    const cachedProjection = cached.richTextProjection;
    if (cachedProjection === null && cached.renderedRichBlocks.length > 0) {
        return false;
    }
    const expectedNodes: HTMLElement[] = [];
    for (let index = 0; index < cached.renderedRichBlocks.length; index += 1) {
        const record = cached.renderedRichBlocks[index];
        const projected = cachedProjection?.immutableBlocks[index];
        if (!record || !projected || record.start !== projected.start || record.end !== projected.end || record.signature !== projected.signature) {
            return false;
        }
        if (record.nodes.length === 0 || record.nodes.some((node) => node.parentElement !== settled)) {
            return false;
        }
        expectedNodes.push(...record.nodes);
    }
    const settledChildren = Array.from(settled.children);
    return settledChildren.length === cached.renderedRichNodeCount && settledChildren.length === expectedNodes.length && settledChildren.every((node, index) => node === expectedNodes[index]);
};

const detachBlocksFrom = (cached: StreamingElementCache, index: number): HTMLElement[] => {
    const detached = cached.renderedRichBlocks.slice(index).flatMap((record) => record.nodes);
    cached.renderedRichNodeCount -= detached.length;
    cached.renderedRichBlocks.splice(index);
    return detached;
};

const collectReusableInlineMediaCards = (nodes: readonly ChildNode[]): InlineMediaCardPreservation | null => {
    const roots = nodes.filter((node): node is HTMLElement => node instanceof HTMLElement && hasInlineMediaCards(node));
    return roots.length === 0 ? null : collectInlineMediaCardPreservation(roots);
};

const removeUnreusedNodes = (cached: StreamingElementCache, nodes: readonly ChildNode[]): void => {
    if (nodes.length === 0) {
        return;
    }
    const renderedNodes = new Set<ChildNode>(cached.renderedRichBlocks.flatMap((record) => record.nodes));
    for (const node of nodes) {
        if (!renderedNodes.has(node)) {
            node.remove();
        }
    }
};

const resolveMatchingPrefixCount = (cached: StreamingElementCache, blocks: readonly StreamingRichBlock[]): number => {
    let matchingCount = 0;
    while (matchingCount < cached.renderedRichBlocks.length && matchingCount < blocks.length) {
        const current = cached.renderedRichBlocks[matchingCount];
        const next = blocks[matchingCount];
        if (!current || !next || current.signature !== next.signature || current.start !== next.start || current.end !== next.end) {
            break;
        }
        matchingCount += 1;
    }
    return matchingCount;
};

const canPromoteMutableTail = (cached: StreamingElementCache, projection: StreamingRichBlockProjection, block: StreamingRichBlock, tail: HTMLElement): boolean => {
    const previousProjection = cached.richTextProjection;
    if (previousProjection === null || tail.children.length === 0) {
        return false;
    }
    const previousMutableSource = resolveStreamingMutableSource(previousProjection);
    const blockSource = projection.source.slice(block.start, block.end);
    if (!previousMutableSource || !blockSource.startsWith(previousMutableSource)) {
        return false;
    }
    return true;
};

const promoteMutableTail = (settled: HTMLElement, tail: HTMLElement, block: StreamingRichBlock): RenderedStreamingBlockRecord => {
    const nodes = Array.from(tail.children).filter((element): element is HTMLElement => element instanceof HTMLElement);
    moveStreamingNodes(nodes, tail, settled);
    return {
        ...block,
        nodes
    };
};

const renderImmutableBlocks = (inputArguments: StreamingRegionRenderArguments, projection: StreamingRichBlockProjection, settled: HTMLElement, tail: HTMLElement, blocks: readonly StreamingRichBlock[], startIndex: number, preservation: InlineMediaCardPreservation | null, allowTailPromotion: boolean): { changedNodes: HTMLElement[]; promotedTail: boolean } => {
    const changedNodes: HTMLElement[] = [];
    let promotedTail = false;
    if (startIndex >= blocks.length) return { changedNodes, promotedTail };
    const previousRoot = inputArguments.cached.streamText ?? tail;
    const previousProjection = inputArguments.cached.richTextProjection;
    const appendsPreviousSource = projection.source.startsWith(previousProjection?.source ?? '');
    const firstBlock = blocks[startIndex];
    const promoteFirst = allowTailPromotion && firstBlock !== undefined && canPromoteMutableTail(inputArguments.cached, projection, firstBlock, tail);
    const parsesBlocks = !promoteFirst || startIndex + 1 < blocks.length;
    const priorReveal = appendsPreviousSource && parsesBlocks && dom.resolve(`.${STREAM_WORD_CLASS}`, previousRoot) !== null ? captureStreamingRevealState(previousRoot) : null;
    const retainedChildCount = settled.childNodes.length;
    const retainedText = priorReveal !== null && previousProjection !== null && settled.childElementCount === inputArguments.cached.renderedRichNodeCount ? (settled.textContent ?? '') : null;
    let parsedBlocks = false;
    for (let index = startIndex; index < blocks.length; index += 1) {
        const block = blocks[index];
        if (!block) {
            continue;
        }
        const blockSource = projection.source.slice(block.start, block.end);
        if (index === startIndex && promoteFirst) {
            if (previousProjection === null) throw new Error('Tail promotion requires its prior projection');
            if (block.type !== 'code' || blockSource.slice(resolveStreamingMutableSource(previousProjection).length).trim() !== '') {
                const completedMarkup = block.type === 'table' ? inputArguments.messageManager.renderMarkdownContent(blockSource, { sortableTables: true }) : inputArguments.messageManager.renderMarkdownContent(blockSource);
                patchRichTextContent(tail, completedMarkup);
            }
            const promoted = promoteMutableTail(settled, tail, block);
            if (preservation !== null) {
                for (const node of promoted.nodes) {
                    discardInlineMediaCardsFromPreservation(node, preservation);
                }
            }
            inputArguments.cached.renderedRichBlocks.push(promoted);
            inputArguments.cached.renderedRichNodeCount += promoted.nodes.length;
            changedNodes.push(...promoted.nodes);
            promotedTail = true;
            continue;
        }
        const markup = block.type === 'table' ? inputArguments.messageManager.renderMarkdownContent(blockSource, { sortableTables: true }) : inputArguments.messageManager.renderMarkdownContent(blockSource);
        const rendered = parseRenderedBlock(settled, block, markup, preservation);
        parsedBlocks = true;
        inputArguments.cached.renderedRichBlocks.push(rendered);
        inputArguments.cached.renderedRichNodeCount += rendered.nodes.length;
        changedNodes.push(...rendered.nodes);
    }
    if (parsedBlocks && priorReveal !== null && priorReveal.ranges.length > 0) {
        const subtrees = retainedText !== null && settled.childNodes.length === retainedChildCount + changedNodes.length && priorReveal.text.startsWith(retainedText) && changedNodes.every((node) => !node.matches(`.${STREAM_WORD_CLASS}, ${STREAM_WORD_CONTINUATION_SELECTOR}`)) ? { roots: changedNodes, textOffset: retainedText.length } : undefined;
        restoreStreamingRevealState(settled, priorReveal, subtrees);
    }
    return { changedNodes, promotedTail };
};

const renderStreamingRichTextRegion = (inputArguments: StreamingRegionRenderArguments): StreamingRegionRenderResult => {
    const settled = inputArguments.cached.streamTextSettled;
    const tail = inputArguments.cached.streamTextTail;
    if (!(settled instanceof HTMLElement) || !(tail instanceof HTMLElement)) {
        throw new Error('Streaming rich text containers are unavailable');
    }
    const selectionRoot = inputArguments.cached.streamText ?? tail;
    const selection = captureTextSelection(selectionRoot);
    const tailScroll = inputArguments.verifiedAppend ? readKeyedScrollableState(tail, 'assistant-previews') : null;
    const source = inputArguments.source;
    const previousProjection = inputArguments.cached.richTextProjection;
    const previousMutableSource = previousProjection === null ? null : resolveStreamingMutableSource(previousProjection);
    const renderEpoch = inputArguments.messageManager.getWorkerRenderEpoch();
    if (previousProjection !== null && inputArguments.cached.richTextRenderEpoch === renderEpoch && previousProjection.immutableBlocks.length === inputArguments.cached.renderedRichBlocks.length && incrementalCacheIsValid(inputArguments.cached, settled, tail)) {
        const appendedProjection = { ...previousProjection, source, reusedImmutableBlockCount: previousProjection.immutableBlocks.length };
        const block = patchStreamingFootnoteBlock(tail, previousProjection, appendedProjection, (blockSource) => renderMutableMarkdownSource(blockSource, inputArguments.messageManager, { holdAmbiguousHeader: () => false, onPendingHeader: () => {} }));
        if (block !== null) {
            inputArguments.cached.richTextProjection = appendedProjection;
            restoreTextSelection(selectionRoot, selection);
            if (inputArguments.verifiedAppend) applyKeyedScrollableState(tail, tailScroll, { scope: 'assistant-previews', followNewPreviews: true });
            return { updated: true, postRenderTargets: [block] };
        }
    }
    const projection = projectStreamingRichTextBlocks(source, inputArguments.cached.richTextProjection);
    if (previousProjection !== null && previousProjection.mutableStart !== projection.mutableStart) cancelPendingMarkdownHeader(inputArguments.cached);
    const incrementalProjectionMatchesCache = inputArguments.cached.richTextRenderEpoch === renderEpoch && projection.reusedImmutableBlockCount === inputArguments.cached.renderedRichBlocks.length && incrementalCacheIsValid(inputArguments.cached, settled, tail);
    const rebuilt = !incrementalProjectionMatchesCache && (inputArguments.cached.richTextRenderEpoch !== renderEpoch || !cacheIsValid(inputArguments.cached, settled));
    const matchingCount = incrementalProjectionMatchesCache ? inputArguments.cached.renderedRichBlocks.length : rebuilt ? 0 : resolveMatchingPrefixCount(inputArguments.cached, projection.immutableBlocks);
    const retainsSettled = !rebuilt && matchingCount === inputArguments.cached.renderedRichBlocks.length;
    const previewScroll = inputArguments.verifiedAppend && !retainsSettled ? readKeyedScrollableState(selectionRoot, 'assistant-previews') : tailScroll;
    const entersNewBoxes = retainsSettled && previousProjection !== null && source.startsWith(previousProjection.source);
    const previousBoxes = collectStreamingBoxes([tail]);
    const staleNodes: ChildNode[] = rebuilt ? Array.from(settled.childNodes) : detachBlocksFrom(inputArguments.cached, matchingCount);
    if (rebuilt) {
        inputArguments.cached.renderedRichBlocks = [];
        inputArguments.cached.renderedRichNodeCount = 0;
    }
    const preservation = matchingCount < projection.immutableBlocks.length ? collectReusableInlineMediaCards([...staleNodes, tail]) : null;
    const immutableRender = renderImmutableBlocks(inputArguments, projection, settled, tail, projection.immutableBlocks, matchingCount, preservation, !rebuilt);
    removeUnreusedNodes(inputArguments.cached, staleNodes);
    const changedNodes = immutableRender.changedNodes;
    const previewRoots = inputArguments.verifiedAppend && retainsSettled ? [...changedNodes, tail] : selectionRoot;
    const mutableSource = resolveStreamingMutableSource(projection);
    const tailChanged = rebuilt || immutableRender.promotedTail ? tail.hasChildNodes() || mutableSource !== '' : previousMutableSource !== mutableSource;
    if (tailChanged) {
        const renderMutable = (): string =>
            renderMutableMarkdownSource(
                mutableSource,
                inputArguments.messageManager,
                resolveStreamingHeaderPresentation(inputArguments.cached, inputArguments.messageManager, source, () => {
                    const heldBoxes = collectStreamingBoxes([tail]);
                    patchRichTextContent(tail, renderMutable());
                    enterNewStreamingBoxes([tail], heldBoxes);
                    inputArguments.messageManager.postRenderRequest(tail, 'streamingText');
                })
            );
        const tailMarkup = renderMutable();
        patchRichTextContent(tail, tailMarkup, previousProjection !== null && !source.startsWith(previousProjection.source) ? 'replacement' : 'append');
        changedNodes.push(...Array.from(tail.children).filter((element): element is HTMLElement => element instanceof HTMLElement));
    }
    if (entersNewBoxes) enterNewStreamingBoxes(changedNodes, previousBoxes);
    inputArguments.cached.richTextRenderEpoch = renderEpoch;
    inputArguments.cached.richTextProjection = projection;
    restoreTextSelection(selectionRoot, selection);
    const updated = staleNodes.length > 0 || changedNodes.length > 0 || tailChanged;
    if (inputArguments.verifiedAppend && updated) applyKeyedScrollableState(previewRoots, previewScroll, { scope: 'assistant-previews', followNewPreviews: true });
    return {
        updated,
        postRenderTargets: Array.from(new Set(changedNodes))
    };
};

export { renderStreamingRichTextRegion };
