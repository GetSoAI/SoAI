/* SoAI - Presence motion keyframes for appearing, disappearing and resizing controls [frontend/assets/ts/core/animations/presence/presenceMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { startAnimationOnSteadyFrame } from '@core/animations/steadyFrameStart.ts';
import { buildPresenceLayoutKeyframes, capturePresenceLayoutFrame, measurePresenceGeometry, parsePixels, readComputedStyle, type PresenceKeyframe } from '@core/animations/presence/presenceGeometry.ts';
import { canAnimatePresence, isPresenceAtomic } from '@core/animations/presence/presenceEligibility.ts';
import { dom } from '@core/dom/dom.ts';
import { isModalMotionLayer, MODAL_ROOT_CLASS } from '@core/modals/guards.ts';
import { readPresenceTokens, type PresenceTokens } from '@core/animations/presence/presenceTokens.ts';

interface PresenceFrame {
    visual: PresenceKeyframe;
    layout: PresenceKeyframe | null;
}

interface PresenceSize {
    width: number;
    height: number;
}

interface PresenceOpacityOptions {
    fromOpacity?: number;
}

type PresencePhase = 'enter' | 'exit' | 'morph';

const runningPresenceAnimations = new Map<Element, { animation: Animation; phase: PresencePhase; retainedChildren: readonly Animation[] }>();
const heldPresenceExits = new WeakMap<Element, Animation>();

const canAnimate = (element: HTMLElement): boolean => typeof element.animate === 'function';

const trackPresenceAnimation = (element: HTMLElement, animation: Animation, phase: PresencePhase, retainedChildren: readonly Animation[] = [], deferred = false): Animation => {
    const windowRef = element.ownerDocument.defaultView;
    if (windowRef === null) throw new Error('Presence animations require an owning window');
    const modalExit = phase === 'exit' && (element.classList.contains(MODAL_ROOT_CLASS) || isModalMotionLayer(element));
    if (deferred) {
        animation.pause();
        animation.currentTime = 0;
    } else if (!modalExit) startAnimationOnSteadyFrame(windowRef, animation);
    runningPresenceAnimations.set(element, { animation, phase, retainedChildren });
    const forget = (): void => {
        if (runningPresenceAnimations.get(element)?.animation === animation) {
            runningPresenceAnimations.delete(element);
        }
    };
    const holdFinishedExit = (): void => {
        if (phase === 'exit' && runningPresenceAnimations.get(element)?.animation === animation) heldPresenceExits.set(element, animation);
    };
    animation.addEventListener('finish', holdFinishedExit, { once: true });
    animation.addEventListener('finish', forget, { once: true });
    animation.addEventListener('cancel', forget, { once: true });
    return animation;
};

const isPresenceAnimating = (element: Element): boolean => runningPresenceAnimations.has(element);

const resolvePresenceAnimation = (element: Element): Animation | null => runningPresenceAnimations.get(element)?.animation ?? null;

const hasPresenceAnimationInSubtree = (root: Element): boolean => {
    for (const animatedElement of runningPresenceAnimations.keys()) {
        if (root.contains(animatedElement)) return true;
    }
    return false;
};

const deferUntilPresencePhaseSettles = (element: Element, phase: PresencePhase, complete: () => void): boolean => {
    const pending = new Set<Animation>();
    for (let ancestor: Element | null = element; ancestor !== null; ancestor = ancestor.parentElement) {
        const record = runningPresenceAnimations.get(ancestor);
        if (record?.phase === phase) pending.add(record.animation);
    }
    if (pending.size === 0) return false;
    for (const animation of pending) {
        const settle = (): void => {
            animation.removeEventListener('finish', settle);
            animation.removeEventListener('cancel', settle);
            pending.delete(animation);
            if (pending.size === 0) complete();
        };
        animation.addEventListener('finish', settle);
        animation.addEventListener('cancel', settle);
    }
    return true;
};

const deferUntilPresenceExitsSettle = (element: Element, complete: () => void): boolean => deferUntilPresencePhaseSettles(element, 'exit', complete);

const deferUntilPresenceEntersSettle = (element: Element, complete: () => void): boolean => deferUntilPresencePhaseSettles(element, 'enter', complete);

const isPresenceMorphing = (element: Element): boolean => runningPresenceAnimations.get(element)?.phase === 'morph';

const finishPresenceAnimations = (root: Document | Element): void => {
    for (const [element, record] of runningPresenceAnimations) {
        if (root.contains(element) || root === element.ownerDocument) {
            record.animation.finish();
        }
    }
};

const releaseHeldPresenceExit = (element: Element): void => {
    const held = heldPresenceExits.get(element);
    heldPresenceExits.delete(element);
    held?.cancel();
};

const stopPresenceAnimation = (element: Element): void => {
    const record = runningPresenceAnimations.get(element);
    runningPresenceAnimations.delete(element);
    record?.animation.cancel();
    record?.retainedChildren.forEach((animation) => animation.cancel());
    releaseHeldPresenceExit(element);
};

const interruptPresenceAnimation = (element: HTMLElement, tokens: PresenceTokens, visualOnly: boolean): PresenceFrame | null => {
    releaseHeldPresenceExit(element);
    const animation = runningPresenceAnimations.get(element)?.animation;
    const style = animation ? readComputedStyle(element) : null;
    if (!animation || !style) {
        animation?.cancel();
        return null;
    }
    const visual: PresenceKeyframe = {};
    if (tokens.opacityFrom !== null) visual['opacity'] = style.opacity;
    if (tokens.scaleFrom !== 1) visual['scale'] = style.scale;
    if (tokens.blurFrom !== '0px' && tokens.blurFrom !== '0') visual['filter'] = style.filter;
    if (tokens.translateFrom) visual['translate'] = style.translate;
    const frame = {
        visual,
        layout: visualOnly ? null : capturePresenceLayoutFrame(style, measurePresenceGeometry(element))
    };
    stopPresenceAnimation(element);
    return frame;
};
const buildHiddenVisualKeyframe = (tokens: PresenceTokens): PresenceKeyframe => {
    const keyframe: PresenceKeyframe = {};
    if (tokens.opacityFrom !== null) keyframe['opacity'] = tokens.opacityFrom;
    if (tokens.scaleFrom !== 1) keyframe['scale'] = tokens.scaleFrom;
    if (tokens.blurFrom !== '0px' && tokens.blurFrom !== '0') keyframe['filter'] = `blur(${tokens.blurFrom})`;
    if (tokens.translateFrom) keyframe['translate'] = tokens.translateFrom;
    return keyframe;
};

const CONTROL_SELECTOR = "button, [role='button'], [data-presence-control]";
const VISUAL_ONLY_ATTRIBUTE = 'data-presence-visual-only';

const resolveVisualTargets = (element: HTMLElement): HTMLElement[] => {
    if (element.matches(CONTROL_SELECTOR) || element.classList.contains(MODAL_ROOT_CLASS) || isPresenceAtomic(element)) {
        return [element];
    }
    const controls = dom.resolveAll(CONTROL_SELECTOR, element).filter((target): target is HTMLElement => target instanceof HTMLElement && target.getClientRects().length > 0);
    return controls.length ? controls : [element];
};

const preparePresenceEnter = (element: HTMLElement, visualOnly = false, options: PresenceOpacityOptions = {}): (() => Animation | null) => {
    validatePresenceOpacityOptions(options);
    if (!canAnimatePresence(element)) {
        return () => {
            stopPresenceAnimation(element);
            return null;
        };
    }
    const tokens = readPresenceTokens(element);
    const targets = resolveVisualTargets(element);
    const ownsVisual = targets.includes(element);
    const children = ownsVisual ? [] : targets.map((target) => preparePresenceEnter(target, true));
    const useVisualOnly = visualOnly || element.hasAttribute(VISUAL_ONLY_ATTRIBUTE);
    const frame = interruptPresenceAnimation(element, tokens, useVisualOnly);
    const layout = buildPresenceLayoutKeyframes(element, useVisualOnly ? null : measurePresenceGeometry(element));
    const from = { ...layout.collapsed, ...frame?.layout, ...(ownsVisual ? (frame?.visual ?? buildHiddenVisualKeyframe(tokens)) : {}) };
    if (ownsVisual && options.fromOpacity !== undefined) from['opacity'] = options.fromOpacity;
    return () => {
        children.forEach((start) => start());
        if (tokens.enterDurationMs <= 0 || !canAnimate(element)) {
            return null;
        }
        const animation = element.animate([from, layout.expanded], { duration: tokens.enterDurationMs, easing: tokens.enterEasing, fill: 'backwards' });
        return trackPresenceAnimation(element, animation, 'enter');
    };
};

const validatePresenceOpacityOptions = (options: PresenceOpacityOptions): void => {
    if (options.fromOpacity !== undefined && (!Number.isFinite(options.fromOpacity) || options.fromOpacity < 0 || options.fromOpacity > 1)) throw new Error('Presence opacity must be finite and between zero and one.');
};

const animatePresenceExit = (element: HTMLElement, visualOnly = false, options: PresenceOpacityOptions = {}): Animation | null => {
    validatePresenceOpacityOptions(options);
    const tokens = readPresenceTokens(element);
    const useVisualOnly = visualOnly || element.hasAttribute(VISUAL_ONLY_ATTRIBUTE);
    const frame = interruptPresenceAnimation(element, tokens, useVisualOnly);
    if (tokens.exitDurationMs <= 0 || !canAnimate(element) || !canAnimatePresence(element)) {
        return null;
    }
    const targets = resolveVisualTargets(element);
    const ownsVisual = targets.includes(element);
    const layout = buildPresenceLayoutKeyframes(element, useVisualOnly ? null : measurePresenceGeometry(element));
    const from = { ...layout.expanded, ...frame?.layout, ...(ownsVisual ? frame?.visual : {}) };
    if (ownsVisual && options.fromOpacity !== undefined) from['opacity'] = options.fromOpacity;
    const to = { ...layout.collapsed, ...(ownsVisual ? buildHiddenVisualKeyframe(tokens) : {}) };
    const animation = element.animate([from, to], { duration: tokens.exitDurationMs, easing: tokens.exitEasing, fill: 'both' });
    trackPresenceAnimation(element, animation, 'exit');
    if (!ownsVisual) {
        targets.forEach((target) => {
            if (runningPresenceAnimations.get(target)?.phase !== 'exit') {
                const childAnimation = animatePresenceExit(target, true);
                const cancelChildExit = (): void => {
                    childAnimation?.cancel();
                };
                animation.addEventListener('cancel', cancelChildExit, { once: true });
            }
        });
    }
    return animation;
};

const measurePresenceSize = (element: HTMLElement): PresenceSize | null => {
    const style = readComputedStyle(element);
    if (!style || style.display === 'none') {
        return null;
    }
    const size = { width: parsePixels(style.width), height: parsePixels(style.height) };
    return size.width > 0 && size.height > 0 ? size : null;
};

const MORPH_THRESHOLD_PX = 0.5;
const CLIP_KEYFRAME: PresenceKeyframe = { overflow: 'clip' };

const animatePresenceMorph = (element: HTMLElement, from: PresenceSize, to: PresenceSize, options: { anchorBottomChild?: Element | null; fadeChildren?: boolean; preserveWrapping?: boolean; preserveOverflow?: boolean; overrideWidthLimits?: boolean; preserveChildInlineSize?: boolean; childWidthsFrom?: ReadonlyMap<Element, number | null>; paddingInlineEndFrom?: number; afterExitOf?: Element } = {}): Animation | null => {
    const tokens = readPresenceTokens(element);
    const widthChanged = Math.abs(from.width - to.width) > MORPH_THRESHOLD_PX;
    const heightChanged = Math.abs(from.height - to.height) > MORPH_THRESHOLD_PX;
    const paddingInlineEnd = options.paddingInlineEndFrom === undefined ? 0 : parsePixels(readComputedStyle(element)?.paddingInlineEnd ?? '');
    const paddingInlineEndChanged = options.paddingInlineEndFrom !== undefined && Math.abs(options.paddingInlineEndFrom - paddingInlineEnd) > MORPH_THRESHOLD_PX;
    if ((!widthChanged && !heightChanged && !paddingInlineEndChanged && options.childWidthsFrom === undefined) || tokens.morphDurationMs <= 0 || !canAnimate(element) || !canAnimatePresence(element, { allowAtomicMorph: true }) || isPresenceAnimating(element)) {
        return null;
    }
    const start: PresenceKeyframe = options.preserveOverflow ? {} : { ...CLIP_KEYFRAME };
    const end: PresenceKeyframe = options.preserveOverflow ? {} : { ...CLIP_KEYFRAME };
    if (options.preserveWrapping !== true) {
        start['whiteSpace'] = 'nowrap';
        end['whiteSpace'] = 'nowrap';
    }
    if (widthChanged) {
        start['minWidth'] = end['minWidth'] = '0px';
        start['width'] = `${from.width}px`;
        end['width'] = `${to.width}px`;
        if (options.overrideWidthLimits === true) {
            start['maxWidth'] = end['maxWidth'] = 'none';
            start['flex'] = end['flex'] = '0 1 auto';
        }
    }
    if (heightChanged) {
        start['minHeight'] = end['minHeight'] = '0px';
        start['height'] = `${from.height}px`;
        end['height'] = `${to.height}px`;
    }
    if (paddingInlineEndChanged) {
        start['paddingInlineEnd'] = `${options.paddingInlineEndFrom}px`;
        end['paddingInlineEnd'] = `${paddingInlineEnd}px`;
    }
    const animationOptions: KeyframeAnimationOptions = { duration: tokens.morphDurationMs, easing: tokens.enterEasing, fill: 'backwards' };
    const childFrames: { child: HTMLElement; firstFrame: PresenceKeyframe; lastFrame: PresenceKeyframe }[] = [];
    const fadeChildren = options.fadeChildren !== false && tokens.morphFadeFrom !== 1;
    const synchronizeChildren = options.preserveChildInlineSize === true || options.childWidthsFrom !== undefined;
    const anchor = heightChanged ? options.anchorBottomChild : null;
    if (fadeChildren || synchronizeChildren || anchor) {
        for (const child of Array.from(element.children)) {
            if (!(child instanceof HTMLElement) || !canAnimate(child) || !canAnimatePresence(child)) continue;
            const firstFrame: PresenceKeyframe = {};
            const lastFrame: PresenceKeyframe = {};
            if (child === anchor) {
                firstFrame['translate'] = `0 ${from.height - to.height}px`;
                lastFrame['translate'] = '0 0';
            }
            if ((widthChanged && synchronizeChildren) || options.childWidthsFrom !== undefined) {
                const style = readComputedStyle(child);
                const toWidth = style !== null && style.display !== 'none' ? Number.parseFloat(style.width) : Number.NaN;
                const previous = options.childWidthsFrom?.get(child);
                const fromWidth = previous === null ? 0 : (previous ?? toWidth);
                if (style?.position !== 'absolute' && style?.position !== 'fixed' && Number.isFinite(toWidth) && (widthChanged || Math.abs(fromWidth - toWidth) > MORPH_THRESHOLD_PX)) {
                    firstFrame['minInlineSize'] = firstFrame['inlineSize'] = `${fromWidth}px`;
                    lastFrame['minInlineSize'] = lastFrame['inlineSize'] = `${toWidth}px`;
                    if (previous === null) {
                        firstFrame['marginInlineEnd'] = `${-parsePixels(readComputedStyle(element)?.columnGap ?? '')}px`;
                        lastFrame['marginInlineEnd'] = '0px';
                        firstFrame['overflow'] = lastFrame['overflow'] = 'clip';
                    }
                }
            }
            if (fadeChildren) firstFrame['opacity'] = isPresenceMorphing(child) ? (readComputedStyle(child)?.opacity ?? tokens.morphFadeFrom) : tokens.morphFadeFrom;
            if (Object.keys(firstFrame).length === 0) continue;
            childFrames.push({ child, firstFrame, lastFrame });
        }
    }
    if (!widthChanged && !heightChanged && !paddingInlineEndChanged && childFrames.length === 0) return null;
    const synchronized = synchronizeChildren || Boolean(anchor);
    let deferredMotion: { readonly animation: Animation; readonly children: readonly Animation[] } | null = null;
    const deferred =
        options.afterExitOf !== undefined &&
        deferUntilPresenceExitsSettle(options.afterExitOf, () => {
            if (deferredMotion === null || runningPresenceAnimations.get(element)?.animation !== deferredMotion.animation) return;
            const windowRef = element.ownerDocument.defaultView;
            if (element.isConnected && windowRef !== null) [...deferredMotion.children, deferredMotion.animation].forEach((held) => startAnimationOnSteadyFrame(windowRef, held));
            else stopPresenceAnimation(element);
        });
    const retainedChildAnimations = childFrames.map(({ child, firstFrame, lastFrame }) => {
        stopPresenceAnimation(child);
        return trackPresenceAnimation(child, child.animate([firstFrame, lastFrame], animationOptions), 'morph', [], deferred && synchronized);
    });
    const synchronizedAnimations = synchronized ? retainedChildAnimations : [];
    const animation = trackPresenceAnimation(element, element.animate([start, end], animationOptions), 'morph', synchronizedAnimations, deferred);
    if (deferred) deferredMotion = { animation, children: synchronizedAnimations };
    if (synchronizedAnimations.length > 0) {
        const releaseChildren = (): void => {
            animation.removeEventListener('finish', releaseChildren);
            animation.removeEventListener('cancel', releaseChildren);
            synchronizedAnimations.forEach((childAnimation) => childAnimation.cancel());
        };
        animation.addEventListener('finish', releaseChildren);
        animation.addEventListener('cancel', releaseChildren);
    }
    return animation;
};

export { animatePresenceExit, animatePresenceMorph, deferUntilPresenceEntersSettle, deferUntilPresenceExitsSettle, finishPresenceAnimations, hasPresenceAnimationInSubtree, isPresenceAnimating, isPresenceMorphing, measurePresenceSize, preparePresenceEnter, resolvePresenceAnimation, stopPresenceAnimation, validatePresenceOpacityOptions };
export type { PresenceOpacityOptions, PresenceSize };
