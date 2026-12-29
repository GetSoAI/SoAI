/* SoAI - Assistant DOM reconciliation policy for chat rendering [frontend/assets/ts/features/chat/message/assistantDomReconciler.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { preserveChatImageWidgetLoadState } from '@features/chat/attachments/chatImageLoadLifecycle.ts';
import { retainSvgCodePreviews } from '@core/richtextrenderer/svgCodePreview.ts';
import { captureTextSelection, restoreTextSelection } from '@core/dom/textSelection.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { syncElementShell } from '@core/dom/patching.ts';
import { cloneInlineMediaCardsIntoPreservedPositions, restoreInlineMediaCardsFromPreservation } from '@features/chat/message/assistantInlineMediaCardPreservation.ts';
import { collectAssistantDomState, discardInlineMediaCardsFromAssistantDomState, restoreAssistantDomState, type AssistantDomStatePreservation } from '@features/chat/message/assistantDomState.ts';
import { readPreviewImageOpenSource, readPreviewImageSource } from '@features/chat/message/multimediaPreviewImageIdentity.ts';
import { collectMermaidContainersByKey } from '@features/chat/stream/streamDomCache.ts';

type AssistantDomReconcileMode = 'streamingRichText' | 'retainedChildren' | 'terminalFinalize' | 'messageBodyPatch';
type ConnectedReplacementCommit = {
    target: HTMLElement;
    replacementRoot: HTMLElement;
    originalChildren: ReadonlyArray<ChildNode>;
    retainedOriginalChildren: ReadonlySet<ChildNode>;
};

const resolveAssistantDomState = (target: HTMLElement, state: AssistantDomStatePreservation | null | undefined): AssistantDomStatePreservation => {
    return state ?? collectAssistantDomState(target);
};

const moveSourceChildrenIntoConnectedReplacement = (target: HTMLElement, source: HTMLElement): { originalChildren: ChildNode[]; replacementRoot: HTMLElement } => {
    if (target === source) {
        throw new Error('Assistant DOM reconciliation requires separate target and source elements.');
    }
    const originalChildren = Array.from(target.childNodes);
    const replacementRoot = target.ownerDocument.createElement('div');
    target.appendChild(replacementRoot);
    replacementRoot.append(...Array.from(source.childNodes));
    return { originalChildren, replacementRoot };
};

const commitConnectedReplacement = (inputArguments: ConnectedReplacementCommit): void => {
    for (const node of Array.from(inputArguments.replacementRoot.childNodes)) {
        inputArguments.target.insertBefore(node, inputArguments.replacementRoot);
    }
    inputArguments.replacementRoot.remove();
    for (const node of inputArguments.originalChildren) {
        if (inputArguments.retainedOriginalChildren.has(node)) {
            continue;
        }
        if (node.parentNode === inputArguments.target) {
            node.remove();
        }
    }
};

const restoreInlineMediaCards = (container: HTMLElement, state: AssistantDomStatePreservation): void => {
    restoreInlineMediaCardsFromPreservation(container, state.inlineMediaCards);
};

const copyImageDataset = (target: HTMLImageElement, source: HTMLImageElement): void => {
    for (const attribute of Array.from(source.attributes)) {
        if (attribute.name.startsWith('data-')) {
            target.setAttribute(attribute.name, attribute.value);
        }
    }
};

const preserveExistingRemoteImageProxyAttributes = (target: HTMLElement, sourceRoot: HTMLElement): void => {
    const existingImages = dom.resolveAll('img', target).filter((element): element is HTMLImageElement => element instanceof HTMLImageElement);
    const sourceImages = dom.resolveAll('img', sourceRoot).filter((element): element is HTMLImageElement => element instanceof HTMLImageElement);
    const consumed = new Set<HTMLImageElement>();

    for (const sourceImage of sourceImages) {
        const sourceOriginal = readPreviewImageOpenSource(sourceImage);
        if (!sourceOriginal) {
            continue;
        }
        const existingImage = existingImages.find((candidate) => !consumed.has(candidate) && readPreviewImageOpenSource(candidate) === sourceOriginal) ?? null;
        if (existingImage === null) {
            continue;
        }
        consumed.add(existingImage);
        const existingSource = readPreviewImageSource(existingImage);
        if (existingSource && existingSource !== readPreviewImageSource(sourceImage)) {
            sourceImage.setAttribute('src', existingSource);
        }
        copyImageDataset(sourceImage, existingImage);
        preserveChatImageWidgetLoadState(existingImage, sourceImage);
    }
};

const reconcileConnectedReplacement = (target: HTMLElement, source: HTMLElement, state: AssistantDomStatePreservation): void => {
    const replacement = moveSourceChildrenIntoConnectedReplacement(target, source);
    restoreInlineMediaCards(replacement.replacementRoot, state);
    const retainedOriginalChildren = new Set(replacement.originalChildren.filter((originalChild) => originalChild.parentNode !== target));
    for (const originalChild of replacement.originalChildren) {
        if (originalChild instanceof HTMLElement && originalChild.parentNode === target) {
            discardInlineMediaCardsFromAssistantDomState(originalChild, state);
        }
    }
    commitConnectedReplacement({
        target,
        replacementRoot: replacement.replacementRoot,
        originalChildren: replacement.originalChildren,
        retainedOriginalChildren
    });
    restoreAssistantDomState(target, state);
};

const reconcileRetainedChildren = (target: HTMLElement, source: HTMLElement, state: AssistantDomStatePreservation, preservedPreviews: Map<Element, Element>): void => {
    if (target === source) {
        throw new Error('Assistant incremental DOM reconciliation requires separate target and source elements.');
    }
    const sourceRoot = target.ownerDocument.createElement('div');
    sourceRoot.append(...Array.from(source.childNodes));
    const retainedCards = cloneInlineMediaCardsIntoPreservedPositions(sourceRoot, state.inlineMediaCards, target);
    preserveExistingRemoteImageProxyAttributes(target, sourceRoot);
    const requestedDiagrams = collectMermaidContainersByKey(sourceRoot);
    const preservedSourceByElement = new Map<Element, Element | null>(preservedPreviews);
    for (const [card, clone] of retainedCards) preservedSourceByElement.set(card, clone);
    for (const [key, diagrams] of state.mermaidContainers) {
        for (const [index, diagram] of diagrams.entries()) {
            preservedSourceByElement.set(diagram, requestedDiagrams.get(key)?.[index] ?? null);
        }
    }
    reconcileChildNodes(target, Array.from(sourceRoot.childNodes), { preservedSourceByElement });
    for (const [card, clone] of retainedCards) {
        if (target.contains(clone)) clone.replaceWith(card);
        if (target.contains(card)) syncElementShell({ target: card, source: clone });
    }
    restoreAssistantDomState(target, state);
};

const reconcileAssistantDom = (inputArguments: { target: HTMLElement; source: HTMLElement; mode: AssistantDomReconcileMode; state?: AssistantDomStatePreservation | null }): void => {
    const selection = captureTextSelection(inputArguments.target);
    const state = resolveAssistantDomState(inputArguments.target, inputArguments.state);
    const inPlace = inputArguments.mode === 'streamingRichText' || inputArguments.mode === 'retainedChildren';
    const preservedPreviews = retainSvgCodePreviews(inputArguments.target, inputArguments.source, inPlace);
    if (inPlace) {
        reconcileRetainedChildren(inputArguments.target, inputArguments.source, state, preservedPreviews);
    } else {
        reconcileConnectedReplacement(inputArguments.target, inputArguments.source, state);
    }
    restoreTextSelection(inputArguments.target, selection);
};

const insertOrReplaceAssistantDomChild = (inputArguments: { parent: Node; element: HTMLElement; anchor: ChildNode | null; state: AssistantDomStatePreservation; target?: HTMLElement | null }): HTMLElement => {
    const target = inputArguments.target ?? null;
    if (target !== null) {
        retainSvgCodePreviews(target, inputArguments.element);
        preserveExistingRemoteImageProxyAttributes(target, inputArguments.element);
    }
    inputArguments.parent.insertBefore(inputArguments.element, inputArguments.anchor);
    restoreInlineMediaCards(inputArguments.element, inputArguments.state);
    restoreAssistantDomState(inputArguments.element, inputArguments.state);
    if (target !== null && target.parentNode === inputArguments.parent) {
        discardInlineMediaCardsFromAssistantDomState(target, inputArguments.state);
        target.remove();
    }
    return inputArguments.element;
};

const discardAssistantDomNode = (root: HTMLElement, state: AssistantDomStatePreservation): void => {
    discardInlineMediaCardsFromAssistantDomState(root, state);
};

export { discardAssistantDomNode, insertOrReplaceAssistantDomChild, reconcileAssistantDom };
