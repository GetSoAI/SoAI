/* SoAI - Chat feature assistant timeline segment patching [frontend/assets/ts/features/chat/message/assistantTimelineSegmentPatching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { MORPH_ATTRIBUTE } from '@features/chat/message/messageview/inlineActivityHeaderMotion.ts';
import { canAnimateGroupRows, collectGroupOutcomes, presentActivityGroupPatch, resolveGroupPromotionDurationMs } from '@features/chat/message/activityGroupMotion.ts';
import { CHAT_MESSAGE_ENTER_PRESERVED_CLASS_NAMES } from '@features/chat/message/messageMotion.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { preserveBoundedVerticalResizeState } from '@core/dom/boundedVerticalResize.ts';
import { resolveHTMLElement, haveEqualChildNodes, syncAttributeValue, syncAttributes, syncClass } from '@core/dom/patching.ts';
import { patchAssistantBodyChildrenInPlace } from '@features/chat/message/assistantBodyKeyedReconciler.ts';
import { reconcileAssistantDom } from '@features/chat/message/assistantDomReconciler.ts';
import type { AssistantDomStatePreservation } from '@features/chat/message/assistantDomState.ts';
import { ASSISTANT_TEXT_FRAGMENT_SELECTOR, collectCanonicalStreamingTextChildNodes, hasMountedHtmlCodePreview, resolveAssistantTextFragment, retainAssistantTextFragments } from '@features/chat/message/assistantStreamingDomState.ts';
import { formatAssistantBodySegmentSignature } from '@features/chat/message/assistantMessageMarkupParts.ts';
import { ASSISTANT_ACTIVITY_WIDGETS_ATTRIBUTE } from '@features/chat/message/assistantResponseMarkup.ts';
import { patchInlineActivityHeaderChildrenInPlace } from '@features/chat/message/messageview/inlineActivityHeaderChildrenPatching.ts';
import { COLLAPSED_LOADING_CONTENT_SELECTOR } from '@features/chat/message/messageview/loadingActivityCollapsePolicy.ts';
import { patchToolDetailsMarkup } from '@features/chat/message/assistantToolDetailsPatching.ts';
import { INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { INLINE_ACTIVITY_DETAILS_EXPANDING_ATTRIBUTE, isInlineActivityDetailsClosing } from '@features/chat/message/inlineActivityDetailsMotion.ts';
import { INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE } from '@features/chat/message/inlineActivityDetailsPendingState.ts';
import { resolveDirectStreamSegments } from '@features/chat/stream/streamSegmentsMarker.ts';
import { patchRichTextContent } from '@features/chat/stream/streamRichTextPatching.ts';
import { patchStreamingPlainTextContinuation } from '@features/chat/stream/streamRichTextTailContinuation.ts';
import { wrapStreamingTextFadeTailHtml } from '@features/chat/stream/streamingTextFadeTail.ts';
import { normalizeStreamingRevealTree } from '@features/chat/stream/streamingTextFadeWrap.ts';

const PRESERVED_INLINE_ACTIVITY_ATTRIBUTE_NAMES = new Set<string>([MORPH_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_EXPANDING_ATTRIBUTE, 'data-collapsing', 'data-collapsed', INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE]);

const resolveDirectInlineActionUpdateText = (root: HTMLElement): HTMLElement | null => {
    for (const child of Array.from(root.children)) {
        if (child instanceof HTMLElement && child.classList.contains('inline-action-update-text')) {
            return child;
        }
    }
    return null;
};

const resolveDirectInlineActivityHeader = (root: HTMLElement): HTMLElement | null => {
    for (const child of Array.from(root.children)) {
        if (child instanceof HTMLElement && child.classList.contains('inline-activity-header')) {
            return child;
        }
    }
    return null;
};

const hasDirectInlineActivityDetails = (root: HTMLElement): boolean => {
    for (const child of Array.from(root.children)) {
        if (child instanceof HTMLElement && child.classList.contains('inline-activity-details')) {
            return true;
        }
    }
    return false;
};

const isStreamingTextRoot = (element: HTMLElement): boolean => element.getAttribute('data-stream-text') === 'true';

const isTimelineTextRoot = (element: HTMLElement): boolean => element.classList.contains('message-stream-text-block') || isStreamingTextRoot(element);

type StreamingTextSettlementProof = {
    immutableNodes: readonly HTMLElement[];
    settled: HTMLElement;
    tail: HTMLElement;
};

const flattenStreamingTextRoot = (element: HTMLElement): boolean => {
    if (!isStreamingTextRoot(element)) {
        return false;
    }
    element.replaceChildren(...collectCanonicalStreamingTextChildNodes(element));
    return true;
};

const createRichTextSourceRoot = (target: HTMLElement, html: string): HTMLElement => {
    const source = target.ownerDocument.createElement('div');
    const fragment = createHtmlFragment({ documentRef: target.ownerDocument, html, context: target });
    source.append(...Array.from(fragment.childNodes));
    return source;
};

const cloneElement = (element: HTMLElement): HTMLElement => {
    const cloned = element.cloneNode(true);
    if (!(cloned instanceof HTMLElement)) {
        throw new Error('Streaming text settlement failed to clone an element');
    }
    return cloned;
};

const createChildNodeSourceRoot = (target: HTMLElement, nodes: readonly ChildNode[]): HTMLElement => {
    const source = target.ownerDocument.createElement('div');
    source.append(...nodes.map((node) => node.cloneNode(true)));
    return source;
};

const normalizedRevealChildrenEqual = (existing: HTMLElement, source: HTMLElement): boolean => {
    const normalizedExisting = cloneElement(existing);
    normalizeStreamingRevealTree(normalizedExisting);
    normalizedExisting.normalize();
    return haveEqualChildNodes(normalizedExisting, source);
};

const proofMatchesStreamingContainers = (proof: StreamingTextSettlementProof, settled: HTMLElement, tail: HTMLElement): boolean => {
    if (proof.settled !== settled || proof.tail !== tail || settled.children.length !== proof.immutableNodes.length) {
        return false;
    }
    return proof.immutableNodes.every((node, index) => settled.children[index] === node);
};

const resolveDirectStreamingTextContainers = (root: HTMLElement): { settled: HTMLElement; tail: HTMLElement } | null => {
    let settled: HTMLElement | null = null;
    let tail: HTMLElement | null = null;
    for (const child of Array.from(root.children)) {
        if (!(child instanceof HTMLElement)) {
            continue;
        }
        const fragment = resolveAssistantTextFragment(child);
        if (fragment === 'settled') {
            settled = child;
        } else if (fragment === 'tail') {
            tail = child;
        }
    }
    return settled !== null && tail !== null && settled !== tail ? { settled, tail } : null;
};

const patchCompletedStreamingTextRoot = (inputArguments: { existing: HTMLElement; created: HTMLElement; assistantDomState?: AssistantDomStatePreservation | null; proof: StreamingTextSettlementProof | null }): boolean => {
    const containers = resolveDirectStreamingTextContainers(inputArguments.existing);
    if (containers === null) {
        return false;
    }
    const { settled, tail } = containers;
    const retainFragments = hasMountedHtmlCodePreview(inputArguments.existing);
    const proofMatches = inputArguments.proof !== null && proofMatchesStreamingContainers(inputArguments.proof, settled, tail);
    const createdChildren = Array.from(inputArguments.created.childNodes);
    if (createdChildren.length < settled.childNodes.length && !retainFragments) {
        return false;
    }
    const immutableNodeCount = Math.min(settled.childNodes.length, createdChildren.length);
    const createdTail = createChildNodeSourceRoot(inputArguments.created, createdChildren.slice(immutableNodeCount));
    if (!proofMatches) {
        const createdImmutable = createChildNodeSourceRoot(inputArguments.created, createdChildren.slice(0, immutableNodeCount));
        if (!normalizedRevealChildrenEqual(settled, createdImmutable)) {
            if (!retainFragments) return false;
            reconcileAssistantDom({ target: settled, source: createdImmutable, mode: 'streamingRichText', state: inputArguments.assistantDomState ?? null });
        }
    }
    if (!normalizedRevealChildrenEqual(tail, createdTail)) {
        reconcileAssistantDom({ target: tail, source: createdTail, mode: 'streamingRichText', state: inputArguments.assistantDomState ?? null });
    }
    normalizeStreamingRevealTree(settled);
    normalizeStreamingRevealTree(tail);
    if (retainFragments) retainAssistantTextFragments(inputArguments.existing);
    else inputArguments.existing.replaceChildren(...Array.from(settled.childNodes), ...Array.from(tail.childNodes));
    return true;
};

const patchInlineActionUpdateTextAppend = (existingText: HTMLElement, createdText: HTMLElement): boolean => {
    const existingValue = existingText.textContent ?? '';
    const createdValue = createdText.textContent ?? '';
    if (!createdValue.startsWith(existingValue) || createdValue.length === existingValue.length) {
        return false;
    }
    const appendText = createdValue.slice(existingValue.length);
    const proof = cloneElement(existingText);
    const proofResult = patchStreamingPlainTextContinuation({ tail: proof, appendText });
    if (!proofResult.patched) {
        return false;
    }
    normalizeStreamingRevealTree(proof);
    proof.normalize();
    if (!haveEqualChildNodes(proof, createdText)) {
        return false;
    }
    const result = patchStreamingPlainTextContinuation({ tail: existingText, appendText });
    if (!result.patched) {
        throw new Error('Thinking preface continuation changed after validation');
    }
    return result.updated;
};

const patchInlineActionUpdateMarkup = (existing: HTMLElement, created: HTMLElement, applyStreamingReveal: boolean): boolean => {
    const existingText = resolveDirectInlineActionUpdateText(existing);
    const createdText = resolveDirectInlineActionUpdateText(created);
    if (!existingText || !createdText) {
        return false;
    }

    let changed = false;
    if (syncAttributes({ target: existing, source: created })) {
        changed = true;
    }

    const existingTextHtml = existingText.innerHTML;
    const createdTextHtml = createdText.innerHTML;
    const appendedInPlace = applyStreamingReveal && patchInlineActionUpdateTextAppend(existingText, createdText);
    const nextTextHtml = applyStreamingReveal && !appendedInPlace ? wrapStreamingTextFadeTailHtml(createdTextHtml, existingText) : createdTextHtml;
    if (!appendedInPlace && existingTextHtml !== nextTextHtml) {
        if (applyStreamingReveal) {
            patchRichTextContent(existingText, nextTextHtml);
        } else {
            reconcileAssistantDom({ target: existingText, source: createRichTextSourceRoot(existingText, createdTextHtml), mode: 'streamingRichText' });
        }
        changed = true;
    } else if (appendedInPlace) {
        changed = true;
    }

    if (syncClass(existing, created)) {
        changed = true;
    }
    return changed;
};

const patchKeyedContainerMarkup = (inputArguments: { preserveActiveStreamingText: boolean; existing: HTMLElement; created: HTMLElement; container: HTMLElement; disableInsertAnimation: boolean; assistantDomState: AssistantDomStatePreservation | null }): { patched: boolean; detailsChanged: boolean; retainedSignature?: string } => {
    let changed = false;
    if (syncClass(inputArguments.existing, inputArguments.created)) {
        changed = true;
    }
    if (syncAttributes({ target: inputArguments.existing, source: inputArguments.created })) {
        changed = true;
    }
    const contentChanged = patchAssistantBodyChildrenInPlace({
        container: inputArguments.container,
        nextContainer: inputArguments.created,
        assistantDomState: inputArguments.assistantDomState,
        disableInsertAnimation: inputArguments.disableInsertAnimation,
        patchExistingChild: (patchArguments) => patchStreamingTimelineSegmentInPlace({ ...patchArguments, preserveActiveStreamingText: inputArguments.preserveActiveStreamingText })
    });
    if (contentChanged === null) {
        return { patched: false, detailsChanged: false };
    }
    return {
        patched: true,
        detailsChanged: changed || contentChanged,
        ...(inputArguments.preserveActiveStreamingText ? { retainedSignature: formatAssistantBodySegmentSignature(inputArguments.existing.innerHTML) } : {})
    };
};

export const patchStreamingTimelineSegmentInPlace = (inputArguments: { preserveActiveStreamingText?: boolean; existing: HTMLElement; created: HTMLElement; assistantDomState?: AssistantDomStatePreservation | null; applyStreamingReveal?: boolean; disableInsertAnimation?: boolean; streamingTextSettlementProof?: StreamingTextSettlementProof | null }): { patched: boolean; detailsChanged: boolean; retainedSignature?: string } => {
    const { existing, created } = inputArguments;
    const applyStreamingReveal = inputArguments.applyStreamingReveal === true;
    if (inputArguments.preserveActiveStreamingText === true && isStreamingTextRoot(existing) && isTimelineTextRoot(created)) {
        return { patched: true, detailsChanged: false, retainedSignature: formatAssistantBodySegmentSignature(existing.innerHTML) };
    }
    if (existing.classList.contains('inline-activity-group') && created.classList.contains('inline-activity-group')) {
        const summary = existing.firstElementChild;
        const next = created.firstElementChild;
        const members = resolveHTMLElement(':scope > .inline-activity-group-reveal > .inline-activity-group-members', existing);
        const incoming = resolveHTMLElement(':scope > .inline-activity-group-reveal > .inline-activity-group-members', created);
        if (!(summary instanceof HTMLElement) || !(next instanceof HTMLElement) || !members || !incoming) return { patched: false, detailsChanged: false };
        const outcomes = collectGroupOutcomes(incoming, members, summary);
        const formingHeight = existing.hasAttribute('data-forming') ? members.offsetHeight : null;
        const promotionDurationMs = resolveGroupPromotionDurationMs(summary, incoming);
        if (!patchStreamingTimelineSegmentInPlace({ ...inputArguments, existing: summary, created: next }).patched) return { patched: false, detailsChanged: false };
        const changed = patchAssistantBodyChildrenInPlace({ container: members, nextContainer: incoming, assistantDomState: inputArguments.assistantDomState ?? null, disableInsertAnimation: inputArguments.disableInsertAnimation === true || !canAnimateGroupRows(existing), patchExistingChild: patchStreamingTimelineSegmentInPlace });
        if (changed === null) return { patched: false, detailsChanged: false };
        presentActivityGroupPatch(existing, summary, { formingHeight, promotionDurationMs, outcomes });
        return { patched: true, detailsChanged: changed };
    }
    if (!existing.classList.contains('inline-activity') || !created.classList.contains('inline-activity')) {
        if (existing.classList.contains('inline-action-update') && created.classList.contains('inline-action-update')) {
            const detailsChanged = patchInlineActionUpdateMarkup(existing, created, applyStreamingReveal);
            return { patched: true, detailsChanged };
        }
        if (existing.tagName !== created.tagName) {
            return { patched: false, detailsChanged: false };
        }
        if (existing.matches(COLLAPSED_LOADING_CONTENT_SELECTOR) && created.matches(COLLAPSED_LOADING_CONTENT_SELECTOR)) {
            return patchKeyedContainerMarkup({ existing, created, container: resolveDirectStreamSegments(existing) ?? existing, disableInsertAnimation: true, preserveActiveStreamingText: inputArguments.preserveActiveStreamingText === true, assistantDomState: inputArguments.assistantDomState ?? null });
        }
        if (existing.hasAttribute(ASSISTANT_ACTIVITY_WIDGETS_ATTRIBUTE) && created.hasAttribute(ASSISTANT_ACTIVITY_WIDGETS_ATTRIBUTE)) {
            return patchKeyedContainerMarkup({ existing, created, container: existing, disableInsertAnimation: inputArguments.disableInsertAnimation === true, preserveActiveStreamingText: false, assistantDomState: inputArguments.assistantDomState ?? null });
        }
        let changed = false;
        let completedStreamingTextInPlace = false;
        if (isTimelineTextRoot(existing) && isTimelineTextRoot(created) && (isStreamingTextRoot(existing) || existing.firstElementChild?.matches(ASSISTANT_TEXT_FRAGMENT_SELECTOR)) && !isStreamingTextRoot(created)) {
            const completedInPlace = patchCompletedStreamingTextRoot({ existing, created, assistantDomState: inputArguments.assistantDomState ?? null, proof: inputArguments.streamingTextSettlementProof ?? null });
            if (completedInPlace) {
                changed = true;
                completedStreamingTextInPlace = true;
            } else if (flattenStreamingTextRoot(existing)) {
                changed = true;
            }
        }
        if (syncClass(existing, created)) {
            changed = true;
        }
        if (syncAttributes({ target: existing, source: created })) {
            changed = true;
        }
        if (!completedStreamingTextInPlace && !haveEqualChildNodes(existing, created)) {
            const retainedImage = existing.classList.contains('assistant-image-widget') && created.classList.contains('assistant-image-widget');
            reconcileAssistantDom({ target: existing, source: created, mode: retainedImage ? 'retainedChildren' : isTimelineTextRoot(existing) && isTimelineTextRoot(created) ? 'streamingRichText' : 'messageBodyPatch', state: inputArguments.assistantDomState ?? null });
            changed = true;
        }
        return { patched: true, detailsChanged: changed };
    }
    const preservedCollapsed = existing.getAttribute('data-collapsed');
    const wasCollapsing = existing.getAttribute('data-collapsing') === 'true';
    preserveBoundedVerticalResizeState(existing, created);
    let detailsChanged = false;
    if (syncClass(existing, created, CHAT_MESSAGE_ENTER_PRESERVED_CLASS_NAMES)) {
        detailsChanged = true;
    }
    if (syncAttributes({ target: existing, source: created, preservedAttributeNames: PRESERVED_INLINE_ACTIVITY_ATTRIBUTE_NAMES })) {
        detailsChanged = true;
    }

    const existingHeader = resolveDirectInlineActivityHeader(existing);
    const createdHeader = resolveDirectInlineActivityHeader(created);
    if (!existingHeader || !createdHeader) {
        return { patched: false, detailsChanged: false };
    }
    if (patchInlineActivityHeaderChildrenInPlace(existingHeader, createdHeader)) {
        detailsChanged = true;
    }

    if (patchToolDetailsMarkup({ existing, created, patchActivity: patchStreamingTimelineSegmentInPlace, assistantDomState: inputArguments.assistantDomState ?? null, preserveOpenDetails: !wasCollapsing || isInlineActivityDetailsClosing(existing), applyStreamingReveal })) {
        detailsChanged = true;
    }
    if (!wasCollapsing && preservedCollapsed !== null && hasDirectInlineActivityDetails(existing)) {
        syncAttributeValue(existing, 'data-collapsed', preservedCollapsed);
    }
    return { patched: true, detailsChanged };
};

export type { StreamingTextSettlementProof };
