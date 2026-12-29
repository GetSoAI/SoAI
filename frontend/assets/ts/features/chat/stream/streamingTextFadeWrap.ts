/* SoAI - Chat feature streaming text fade wrap [frontend/assets/ts/features/chat/stream/streamingTextFadeWrap.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { prefersReducedMotion } from '@core/animations/prefersReducedMotion.ts';
import { dom } from '@core/dom/dom.ts';
import { captureTextSelection, restoreTextSelection } from '@core/dom/textSelection.ts';

const STREAM_WORD_CLASS = 'stream-word-reveal';
const STREAM_WORD_CONTINUATION_ATTRIBUTE = 'data-stream-word-continuation';
const STREAM_WORD_CONTINUATION_SELECTOR = `[${STREAM_WORD_CONTINUATION_ATTRIBUTE}="true"]`;
const STREAM_REVEAL_ANIMATION_NAMES: ReadonlySet<string> = new Set(['stream-text-reveal', 'stream-word-reveal']);
const INLINE_MEDIA_CARD_SELECTOR = '.chat-inline-media-card[data-inline-media-card="1"]';
const REVEAL_ELEMENT_SELECTOR = `.assistant-activity-widgets > *, .assistant-news-widget, .assistant-plan-widget, .assistant-weather-widget, .assistant-image-widget, ${INLINE_MEDIA_CARD_SELECTOR}`;
const SEMANTIC_INLINE_REVEAL_SELECTOR = 'a, del, em, strong';
const SKIP_ANCESTOR_SELECTOR = `.inline-activity-details, .inline-activity-header, button, math, script, style, svg, ${REVEAL_ELEMENT_SELECTOR}, .${STREAM_WORD_CLASS}, .code-copy-btn, .katex, .katex-display, .math-block, .math-inline, .mermaid-container, .ui-icon, .ui-icon-button`;
const LITERAL_TEXT_ANCESTOR_SELECTOR = 'pre, code, .code-block, .message-code-block';
const CONTINUATION_SKIP_SELECTOR = `${SKIP_ANCESTOR_SELECTOR}, ${LITERAL_TEXT_ANCESTOR_SELECTOR}`;
const MESSAGE_CODE_TEXT_SELECTOR = '.message-code-block > pre > code';
const TRAILING_WORD_GROUP_PATTERN = /\S+\s*$/u;

const pendingRevealRetirements = new WeakMap<Window, Set<HTMLElement>>();

const collectStreamingRevealAnimations = (candidates: readonly Animation[]): Map<HTMLElement, CSSAnimation> => {
    const animations = new Map<HTMLElement, CSSAnimation>();
    for (const animation of candidates) {
        if (animation instanceof CSSAnimation && STREAM_REVEAL_ANIMATION_NAMES.has(animation.animationName) && animation.effect instanceof KeyframeEffect && animation.effect.target instanceof HTMLElement) {
            animations.set(animation.effect.target, animation);
        }
    }
    return animations;
};

const readStreamingRevealAnimations = (root: HTMLElement): Map<HTMLElement, CSSAnimation> => collectStreamingRevealAnimations(root.getAnimations({ subtree: true }));

type TrailingPartialCandidate = Text | 'complete' | null;

const isInsideSkippedAncestor = (textNode: Text): boolean => {
    const parent = textNode.parentElement;
    return parent !== null && (parent.closest(SKIP_ANCESTOR_SELECTOR) !== null || (parent.closest(LITERAL_TEXT_ANCESTOR_SELECTOR) !== null && parent.closest(MESSAGE_CODE_TEXT_SELECTOR) === null));
};

const isSkippedElement = (element: Element): boolean => {
    return element.matches(CONTINUATION_SKIP_SELECTOR);
};

const applyRevealClassToElement = (element: Element): void => {
    if (element instanceof HTMLElement && !element.classList.contains(STREAM_WORD_CLASS)) {
        element.classList.add(STREAM_WORD_CLASS);
    }
};

const applyRevealClassToElementRoots = (root: ParentNode): void => {
    if (root instanceof Element && root.matches(REVEAL_ELEMENT_SELECTOR)) {
        applyRevealClassToElement(root);
    }
    if (!(root instanceof Element || root instanceof DocumentFragment || root instanceof Document)) {
        return;
    }
    for (const element of dom.resolveAll(REVEAL_ELEMENT_SELECTOR, root)) {
        applyRevealClassToElement(element);
    }
};

const splitTextIntoWordGroups = (text: string): ReadonlyArray<string> => {
    const parts = text.split(/(\s+)/);
    const groups: string[] = [];
    for (let index = 0; index < parts.length; index += 2) {
        const word = parts[index] ?? '';
        const whitespace = parts[index + 1] ?? '';
        const group = `${word}${whitespace}`;
        if (group.length > 0) {
            groups.push(group);
        }
    }
    return groups;
};

const appendWordGroupNode = (fragment: DocumentFragment, doc: Document, group: string): HTMLElement | null => {
    if (group.trim().length === 0) {
        fragment.appendChild(doc.createTextNode(group));
        return null;
    }
    const span = doc.createElement('span');
    span.className = STREAM_WORD_CLASS;
    span.textContent = group;
    fragment.appendChild(span);
    return span;
};

const appendRevealRunNodes = (fragment: DocumentFragment, doc: Document, text: string): void => {
    const trailingWordStart = TRAILING_WORD_GROUP_PATTERN.exec(text)?.index ?? text.length;
    if (trailingWordStart > 0) appendWordGroupNode(fragment, doc, text.slice(0, trailingWordStart));
    if (trailingWordStart < text.length) appendWordGroupNode(fragment, doc, text.slice(trailingWordStart));
};

const isPureRevealSpan = (element: HTMLElement): boolean => element.tagName.toLowerCase() === 'span' && element.classList.length === 1 && element.classList.contains(STREAM_WORD_CLASS);

const unwrapRevealSpan = (element: HTMLElement): void => {
    const parent = element.parentElement;
    const selection = parent === null ? null : captureTextSelection(parent, element);
    if (element.parentNode !== null) {
        element.replaceWith(...Array.from(element.childNodes));
    }
    if (parent !== null) restoreTextSelection(parent, selection);
};

const removeRevealClass = (element: HTMLElement): void => {
    element.classList.remove(STREAM_WORD_CLASS);
    if (element.classList.length === 0) {
        element.removeAttribute('class');
    }
};

const retireStreamingRevealElement = (element: HTMLElement): void => {
    const isContinuation = element.getAttribute(STREAM_WORD_CONTINUATION_ATTRIBUTE) === 'true';
    if (isContinuation) {
        removeRevealClass(element);
        return;
    }
    if (isPureRevealSpan(element)) {
        unwrapRevealSpan(element);
        return;
    }
    removeRevealClass(element);
};

const releaseStreamingContinuation = (element: HTMLElement): void => {
    element.removeAttribute(STREAM_WORD_CONTINUATION_ATTRIBUTE);
    if (!element.classList.contains(STREAM_WORD_CLASS) && element.tagName.toLowerCase() === 'span' && element.classList.length === 0) {
        unwrapRevealSpan(element);
    }
};

const releaseStreamingTextContinuation = (root: HTMLElement): void => {
    for (const marker of dom.resolveAll(STREAM_WORD_CONTINUATION_SELECTOR, root)) {
        if (marker instanceof HTMLElement) {
            releaseStreamingContinuation(marker);
        }
    }
};

const normalizeStreamingRevealTree = (root: HTMLElement): boolean => {
    let changed = false;
    const elements = [...(root.matches(`.${STREAM_WORD_CLASS}, ${STREAM_WORD_CONTINUATION_SELECTOR}`) ? [root] : []), ...dom.resolveAll(`.${STREAM_WORD_CLASS}, ${STREAM_WORD_CONTINUATION_SELECTOR}`, root).filter((element): element is HTMLElement => element instanceof HTMLElement)];
    for (const element of elements) {
        if (!element.isConnected && !root.contains(element)) {
            continue;
        }
        const pureSpan = element.tagName.toLowerCase() === 'span' && Array.from(element.classList).every((className) => className === STREAM_WORD_CLASS);
        element.removeAttribute(STREAM_WORD_CONTINUATION_ATTRIBUTE);
        if (pureSpan) {
            unwrapRevealSpan(element);
        } else {
            removeRevealClass(element);
        }
        changed = true;
    }
    return changed;
};

const markStreamingTextContinuation = (root: HTMLElement): void => {
    releaseStreamingTextContinuation(root);
    const continuationRoot = root.lastElementChild?.matches('.footnotes-section') ? root.lastElementChild.previousElementSibling : root;
    if (!(continuationRoot instanceof HTMLElement)) return;
    const revealElements = dom.resolveAll(`.${STREAM_WORD_CLASS}`, continuationRoot);
    for (let index = revealElements.length - 1; index >= 0; index -= 1) {
        const element = revealElements[index];
        if (element instanceof HTMLElement && isPureRevealSpan(element) && element.parentElement?.closest(CONTINUATION_SKIP_SELECTOR) === null) {
            element.setAttribute(STREAM_WORD_CONTINUATION_ATTRIBUTE, 'true');
            return;
        }
    }
    const textNode = findTrailingPartialTextNode(continuationRoot);
    if (textNode === null || textNode.parentNode === null) {
        return;
    }
    const trailingGroup = TRAILING_WORD_GROUP_PATTERN.exec(textNode.data);
    const continuation = trailingGroup && trailingGroup.index > 0 ? textNode.splitText(trailingGroup.index) : textNode;
    const marker = textNode.ownerDocument.createElement('span');
    marker.setAttribute(STREAM_WORD_CONTINUATION_ATTRIBUTE, 'true');
    continuation.replaceWith(marker);
    marker.appendChild(continuation);
};

const isStreamingRevealSettled = (element: HTMLElement): boolean => {
    const animation = collectStreamingRevealAnimations(element.getAnimations()).get(element);
    return animation === undefined || animation.playState === 'finished' || animation.playState === 'idle';
};

const retireSettledStreamingReveals = (windowRef: Window): void => {
    const pending = pendingRevealRetirements.get(windowRef);
    pendingRevealRetirements.delete(windowRef);
    if (pending === undefined) return;
    for (const element of pending) {
        if (element.isConnected && element.classList.contains(STREAM_WORD_CLASS)) retireStreamingRevealElement(element);
    }
};

const handleStreamingRevealAnimationCompletion = (event: AnimationEvent): void => {
    if (!STREAM_REVEAL_ANIMATION_NAMES.has(event.animationName) || !(event.target instanceof HTMLElement)) {
        return;
    }
    const currentTarget = event.currentTarget;
    if (!(currentTarget instanceof HTMLElement) || !currentTarget.contains(event.target)) {
        return;
    }
    if (!event.target.classList.contains(STREAM_WORD_CLASS) || !isStreamingRevealSettled(event.target)) {
        return;
    }
    const windowRef = event.target.ownerDocument.defaultView;
    if (windowRef === null) return;
    const pending = pendingRevealRetirements.get(windowRef);
    if (pending !== undefined) {
        pending.add(event.target);
        return;
    }
    pendingRevealRetirements.set(windowRef, new Set([event.target]));
    windowRef.requestAnimationFrame(() => retireSettledStreamingReveals(windowRef));
};

const armStreamingTextRevealLifecycle = (root: HTMLElement): void => {
    root.addEventListener('animationend', handleStreamingRevealAnimationCompletion);
    root.addEventListener('animationcancel', handleStreamingRevealAnimationCompletion);
};

const resolveTrailingPartialCandidate = (root: ParentNode): TrailingPartialCandidate => {
    const childNodes = root.childNodes;
    for (let index = childNodes.length - 1; index >= 0; index -= 1) {
        const child = childNodes[index];
        if (child instanceof Text) {
            if (child.data.length === 0) {
                continue;
            }
            if (child.data.trim().length === 0 || isInsideSkippedAncestor(child)) {
                return 'complete';
            }
            return child;
        }
        if (child instanceof Element) {
            if (isSkippedElement(child)) {
                return 'complete';
            }
            const candidate = resolveTrailingPartialCandidate(child);
            if (candidate !== null) {
                return candidate;
            }
            return 'complete';
        }
    }
    return null;
};

const findTrailingPartialTextNode = (root: ParentNode): Text | null => {
    const candidate = resolveTrailingPartialCandidate(root);
    return candidate instanceof Text ? candidate : null;
};

const resolveSemanticInlineRevealTarget = (root: ParentNode, textNode: Text): HTMLElement | null => {
    let current = textNode.parentElement;
    let semantic: HTMLElement | null = null;
    while (current !== null) {
        if (current.matches(SEMANTIC_INLINE_REVEAL_SELECTOR)) {
            semantic = current;
        }
        if (current === root) {
            break;
        }
        current = current.parentElement;
    }
    if (semantic === null) {
        return null;
    }
    if (root instanceof HTMLElement && !root.contains(semantic)) {
        return root;
    }
    return semantic;
};

const wrapTextNodeInFadeSpans = (textNode: Text): void => {
    if (textNode.data.length === 0) {
        return;
    }
    const doc = textNode.ownerDocument;
    const fragment = doc.createDocumentFragment();
    appendRevealRunNodes(fragment, doc, textNode.data);
    textNode.replaceWith(fragment);
};

const wrapAllTextNodesInFadeSpans = (root: ParentNode, doc: Document): void => {
    applyRevealClassToElementRoots(root);
    const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const textNodes: Text[] = [];
    let currentNode: Node | null = walker.nextNode();
    while (currentNode) {
        if (currentNode instanceof Text) {
            textNodes.push(currentNode);
        }
        currentNode = walker.nextNode();
    }
    for (const textNode of textNodes) {
        if (isInsideSkippedAncestor(textNode)) {
            continue;
        }
        const semanticRevealTarget = resolveSemanticInlineRevealTarget(root, textNode);
        if (semanticRevealTarget !== null) {
            applyRevealClassToElement(semanticRevealTarget);
            continue;
        }
        wrapTextNodeInFadeSpans(textNode);
    }
};

export { readStreamingRevealAnimations, SEMANTIC_INLINE_REVEAL_SELECTOR, appendRevealRunNodes, appendWordGroupNode, armStreamingTextRevealLifecycle, isInsideSkippedAncestor, markStreamingTextContinuation, normalizeStreamingRevealTree, releaseStreamingContinuation, releaseStreamingTextContinuation, splitTextIntoWordGroups, STREAM_WORD_CLASS, STREAM_WORD_CONTINUATION_ATTRIBUTE, STREAM_WORD_CONTINUATION_SELECTOR };

export const applyStreamingTextFadeToElement = (element: HTMLElement): void => {
    if (prefersReducedMotion(element)) {
        normalizeStreamingRevealTree(element);
        return;
    }
    wrapAllTextNodesInFadeSpans(element, element.ownerDocument);
};
