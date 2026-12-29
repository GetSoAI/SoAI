/* SoAI - Streaming reveal timing and animation continuity [frontend/assets/ts/features/chat/stream/streamRevealProgress.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { collectTextNodes } from '@core/dom/textNodes.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { readStreamingRevealAnimations, STREAM_WORD_CLASS } from '@features/chat/stream/streamingTextFadeWrap.ts';

type RevealEpochRange = { start: number; end: number; epoch: number };

const revealEpochAttribute = 'data-stream-reveal-epoch';

const streamingRevealTimeMs = (root: HTMLElement): number => Number(root.ownerDocument.timeline?.currentTime ?? monotonicMs());

const captureStreamingRevealAnimations = (root: HTMLElement, animations?: ReadonlyMap<HTMLElement, CSSAnimation>): Map<HTMLElement, number> => {
    const epochs = new Map<HTMLElement, number>();
    const now = streamingRevealTimeMs(root);
    for (const [element, animation] of animations ?? readStreamingRevealAnimations(root)) epochs.set(element, now - Number(animation.currentTime ?? 0));
    return epochs;
};

const restoreStreamingRevealAnimations = (root: HTMLElement, epochs: ReadonlyMap<HTMLElement, number>): void => {
    let animationRoot: HTMLElement | null = null;
    for (const element of epochs.keys()) {
        if (!root.contains(element)) continue;
        animationRoot ??= element;
        while (!animationRoot.contains(element)) animationRoot = animationRoot.parentElement ?? root;
        if (animationRoot === root) break;
    }
    if (animationRoot === null) return;
    const now = streamingRevealTimeMs(root);
    for (const [element, animation] of readStreamingRevealAnimations(animationRoot)) {
        const epoch = epochs.get(element);
        if (epoch !== undefined) animation.currentTime = Math.max(0, now - epoch);
    }
};

const moveStreamingNodes = (nodes: readonly ChildNode[], source: HTMLElement, destination: HTMLElement): void => {
    if ('moveBefore' in destination && typeof destination.moveBefore === 'function') {
        for (const node of nodes) destination.moveBefore(node, null);
        return;
    }
    const movingAnimations = captureStreamingRevealAnimations(source);
    for (const node of nodes) destination.appendChild(node);
    restoreStreamingRevealAnimations(destination, movingAnimations);
};

const captureRevealEpochs = (root: HTMLElement, animations?: ReadonlyMap<HTMLElement, CSSAnimation>): RevealEpochRange[] => {
    const ranges: RevealEpochRange[] = [];
    const now = streamingRevealTimeMs(root);
    const animationsByTarget = animations ?? readStreamingRevealAnimations(root);
    if (animationsByTarget.size === 0) return ranges;
    let offset = 0;
    for (const node of collectTextNodes(root)) {
        const start = offset;
        offset += node.length;
        if (start === offset) continue;
        const owner = node.parentElement?.closest(`.${STREAM_WORD_CLASS}`);
        const animation = owner instanceof HTMLElement ? animationsByTarget.get(owner) : undefined;
        if (animation && animation.playState !== 'finished') ranges.push({ start, end: offset, epoch: now - Number(animation.currentTime ?? 0) });
    }
    return ranges;
};

const captureStreamingRevealState = (root: HTMLElement, animations?: ReadonlyMap<HTMLElement, CSSAnimation>) => {
    const hasRevealOwners = root.classList.contains(STREAM_WORD_CLASS) || dom.resolve(`.${STREAM_WORD_CLASS}`, root) !== null;
    return { text: root.textContent ?? '', ranges: hasRevealOwners ? captureRevealEpochs(root, animations) : [], hasRevealOwners };
};

const restoreRevealProgress = (root: HTMLElement, previous?: ReadonlyMap<HTMLElement, number>): void => {
    const epochs = new Map<HTMLElement, number>();
    const now = streamingRevealTimeMs(root);
    for (const element of dom.resolveAll(`[${revealEpochAttribute}]`, root)) {
        if (!(element instanceof HTMLElement)) continue;
        const epoch = Number(element.getAttribute(revealEpochAttribute));
        if (!previous || (previous.get(element) ?? now) !== epoch) epochs.set(element, epoch);
        element.removeAttribute(revealEpochAttribute);
    }
    if (epochs.size > 0) restoreStreamingRevealAnimations(root, epochs);
};

export { captureStreamingRevealAnimations, captureStreamingRevealState, moveStreamingNodes, restoreRevealProgress, revealEpochAttribute, streamingRevealTimeMs };
export type { RevealEpochRange };
