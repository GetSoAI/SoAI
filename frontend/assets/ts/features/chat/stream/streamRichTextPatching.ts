/* SoAI - Incremental DOM patching for rich text streaming content [frontend/assets/ts/features/chat/stream/streamRichTextPatching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createHtmlFragment } from '@core/dom/html.ts';
import { dom } from '@core/dom/dom.ts';
import { collectTextNodes } from '@core/dom/textNodes.ts';
import { prefersReducedMotion } from '@core/animations/prefersReducedMotion.ts';
import { reconcileAssistantDom } from '@features/chat/message/assistantDomReconciler.ts';
import { collectAssistantDomState } from '@features/chat/message/assistantDomState.ts';
import { cloneInlineMediaCardsIntoPreservedPositions } from '@features/chat/message/assistantInlineMediaCardPreservation.ts';
import { restoreMarkdownTableSortState } from '@features/chat/message/assistantMarkdownTableSortState.ts';
import { collectMermaidContainersByKey, restoreMermaidContainersByKey } from '@features/chat/stream/streamDomCache.ts';
import { isInsideSkippedAncestor, markStreamingTextContinuation, normalizeStreamingRevealTree, readStreamingRevealAnimations, releaseStreamingTextContinuation, SEMANTIC_INLINE_REVEAL_SELECTOR, STREAM_WORD_CLASS } from '@features/chat/stream/streamingTextFadeWrap.ts';
import { captureStreamingRevealAnimations, captureStreamingRevealState, restoreRevealProgress, revealEpochAttribute } from '@features/chat/stream/streamRevealProgress.ts';
import { prepareStreamingReveals } from '@features/chat/stream/streamRevealPreparation.ts';
import { appendVerifiedRevealText } from '@features/chat/stream/streamRichTextAppend.ts';

const semanticRevealKey = (element: HTMLElement): string => JSON.stringify([element.tagName, element.textContent, element.getAttribute('href')]);

const retainUnchangedSemanticReveals = (existing: Iterable<Element>, source: HTMLElement, epochs: ReadonlyMap<HTMLElement, number>): void => {
    const candidates = new Map<string, Set<HTMLElement>>();
    for (const element of dom.resolveAll(SEMANTIC_INLINE_REVEAL_SELECTOR, source)) {
        if (!(element instanceof HTMLElement)) continue;
        const key = semanticRevealKey(element);
        const group = candidates.get(key) ?? new Set<HTMLElement>();
        group.add(element);
        candidates.set(key, group);
    }
    for (const element of existing) {
        if (!(element instanceof HTMLElement)) continue;
        const epoch = epochs.get(element);
        if (epoch === undefined) continue;
        const normalized = element.cloneNode(true);
        if (!(normalized instanceof HTMLElement)) throw new Error('Semantic reveal proof did not clone its element');
        normalizeStreamingRevealTree(normalized);
        normalized.normalize();
        const group = candidates.get(semanticRevealKey(normalized));
        const candidate = group === undefined ? undefined : [...group].find((element) => normalized.isEqualNode(element));
        if (!candidate) continue;
        group?.delete(candidate);
        candidate.classList.add(STREAM_WORD_CLASS);
        candidate.setAttribute(revealEpochAttribute, String(epoch));
    }
};

const patchRichTextContent = (target: HTMLElement, html: string, presentation: 'append' | 'replacement' = 'append'): void => {
    const source = target.ownerDocument.createElement('div');
    source.appendChild(createHtmlFragment({ documentRef: target.ownerDocument, html, context: target }));
    normalizeStreamingRevealTree(source);
    source.normalize();
    const state = collectAssistantDomState(target);
    cloneInlineMediaCardsIntoPreservedPositions(source, state.inlineMediaCards);
    restoreMarkdownTableSortState(source, state.markdownTableSortState);
    if (state.mermaidContainers.size > 0) {
        const requestedDiagrams = collectMermaidContainersByKey(source);
        const mermaidClones = new Map<string, HTMLElement[]>();
        for (const [key, diagrams] of state.mermaidContainers) {
            if (!requestedDiagrams.has(key)) continue;
            mermaidClones.set(
                key,
                diagrams.map((diagram) => {
                    const cloned = diagram.cloneNode(true);
                    if (!(cloned instanceof HTMLElement)) throw new Error('Streaming Mermaid presentation did not clone its element');
                    return cloned;
                })
            );
        }
        restoreMermaidContainersByKey(source, mermaidClones);
    }
    const revealDisabled = presentation === 'replacement' || prefersReducedMotion(target) || target.closest('.inline-activity-details') !== null;
    let epochs: ReadonlyMap<HTMLElement, number> | undefined;
    if (!revealDisabled) {
        if (appendVerifiedRevealText(target, source)) return;
        const animations = dom.resolve(`.${STREAM_WORD_CLASS}`, target) ? readStreamingRevealAnimations(target) : undefined;
        if (animations) epochs = captureStreamingRevealAnimations(target, animations);
        const semanticReveals = dom.resolveAll(`.${STREAM_WORD_CLASS}:is(${SEMANTIC_INLINE_REVEAL_SELECTOR})`, target);
        if (semanticReveals.length && epochs) retainUnchangedSemanticReveals(semanticReveals, source, epochs);
        if (collectTextNodes(source).some((node) => !isInsideSkippedAncestor(node))) prepareStreamingReveals(source, captureStreamingRevealState(target, animations));
    }
    releaseStreamingTextContinuation(target);
    reconcileAssistantDom({ target, source, mode: 'streamingRichText', state });
    restoreRevealProgress(target, epochs);
    markStreamingTextContinuation(target);
};

export { patchRichTextContent };
