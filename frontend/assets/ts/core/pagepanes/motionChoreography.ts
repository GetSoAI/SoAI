/* SoAI - Compositor-only pane workspace choreography [frontend/assets/ts/core/pagepanes/motionChoreography.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { awaitPresentationFrame } from '@core/runtime/animationFrames.ts';
import { isAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { LOCALIZATION_CHANGED_EVENT } from '@core/localization/runtime.ts';
import { isRtl } from '@core/layout/direction.ts';
import { dispatchPaneRelayout } from '@core/layout/paneRelayout.ts';
import { animatePagePaneDividers } from '@core/pagepanes/motionDividers.ts';
import { holdPagePaneAnimation, resolvePagePaneShiftFrame, stagePagePaneAnimation, stagePagePaneSurfaceRoll, launchPagePaneAnimations } from '@core/pagepanes/motionAnimations.ts';
import { animatePagePaneGhosts } from '@core/pagepanes/motionGhosts.ts';
import { dom } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureGridColumnTracks, measureLayoutBox, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { PAGE_PANE_CHROME_ATTRIBUTE, PAGE_PANE_LAYOUT_TOLERANCE_PX, PAGE_PANE_OUTLET_CLASS, applyPagePaneSplit, dispatchPagePaneClosePresentation, endPagePaneTransition, holdPagePane, isPagePaneDisplayed, isPagePaneLaidOut, listPagePaneRoots, measurePagePaneBoxes, measurePagePaneOutletOffsets, readPagePaneDuration, readPagePaneToken, sharesPagePaneLayoutClock, stagePagePaneLiveOutlets, transitions, type PagePaneTransition } from '@core/pagepanes/motionStage.ts';
import { animatePagePaneItems, measurePagePaneItems, measurePagePaneTargetItems, resolvePagePaneSection, restorePagePaneScrollAnchor, selectPagePaneItemsArriving, selectPagePaneItemsInView, type PagePaneItemPositions } from '@core/pagepanes/motionContent.ts';
import { collapsePagePaneSpan, resolvePagePaneAnchor, resolvePagePaneLayerMotion, toPagePaneSpan, type PagePaneAnchor, type PagePaneSpan } from '@core/pagepanes/motionWindows.ts';

const PAGE_PANE_ENTERING_PAGE_SELECTOR = ':scope > .page-pane-outlet > [data-section].page-transitioning-in';
const PAGE_PANE_READY_SELECTOR = ':scope > .page-pane-outlet > [data-section].page-content-ready';
const PAGE_PANE_CALM_FRAME_MS = 40;
const PAGE_PANE_CALM_FRAMES = 2;
const PAGE_PANE_CALM_LIMIT_MS = 120;

interface PagePaneWindowPlan {
    readonly origin: PagePaneSpan;
    readonly target: PagePaneSpan;
    readonly anchor: PagePaneAnchor;
}

const listEnteringPageAnimations = (transition: PagePaneTransition): Animation[] =>
    Array.from(transition.after.keys())
        .filter((root) => !transition.before.has(root))
        .flatMap((root) => dom.resolveAll(PAGE_PANE_ENTERING_PAGE_SELECTOR, root).flatMap((section) => section.getAnimations({ subtree: true })))
        .filter((animation) => animation instanceof CSSAnimation && animation.playState === 'running' && Number.isFinite(animation.effect?.getComputedTiming().endTime ?? Infinity));

const awaitPagePaneCalm = async (transition: PagePaneTransition): Promise<void> => {
    const deadline = new AbortController();
    const timer = transition.resources.setTimeout(() => deadline.abort(), PAGE_PANE_CALM_LIMIT_MS);
    try {
        await runWithAbortSignalScope([transition.controller.signal, deadline.signal], async (signal) => {
            let previous: number | null = null;
            let calm = 0;
            while (calm < PAGE_PANE_CALM_FRAMES) {
                if ((await awaitPresentationFrame(signal, 'Pane motion cancelled')) === 'hidden') return;
                const time = monotonicMs();
                calm = previous !== null && time - previous <= PAGE_PANE_CALM_FRAME_MS ? calm + 1 : 0;
                previous = time;
            }
        });
    } catch (error) {
        if (!deadline.signal.aborted || !isAbortError(error)) throw error;
    } finally {
        transition.resources.clearTimeout(timer);
    }
    throwIfAborted(transition.controller.signal);
};

const resolvePagePaneAreas = (container: HTMLElement, boxes: ReadonlyMap<HTMLElement, GeometryBox>, rtl: boolean): Map<HTMLElement, PagePaneSpan> | null => {
    const tracks = measureGridColumnTracks(container);
    if (tracks === null || tracks.length !== boxes.size) return null;
    const areas = new Map<HTMLElement, PagePaneSpan>();
    for (const [root, box] of boxes) {
        const width = tracks[areas.size] ?? box.width;
        areas.set(root, rtl ? { left: box.right - width, right: box.right } : { left: box.left, right: box.left + width });
    }
    return areas;
};

const resolvePagePaneSeam = (container: HTMLElement, root: HTMLElement, spans: ReadonlyMap<HTMLElement, PagePaneSpan>, bounds: GeometryBox, rtl: boolean): number => {
    let seam = rtl ? bounds.right : bounds.left;
    for (const candidate of listPagePaneRoots(container)) {
        if (candidate === root) break;
        const span = spans.get(candidate);
        if (span !== undefined) seam = rtl ? span.left : span.right;
    }
    return seam;
};

const planPagePaneWindows = (transition: PagePaneTransition, areas: ReadonlyMap<HTMLElement, PagePaneSpan>, bounds: GeometryBox, rtl: boolean): Map<HTMLElement, PagePaneWindowPlan> => {
    const { container } = transition;
    const plans = new Map<HTMLElement, PagePaneWindowPlan>();
    const origins = new Map(Array.from(transition.before, ([root, box]) => [root, toPagePaneSpan(box)]));
    for (const [root, target] of areas) {
        const origin = origins.get(root);
        if (origin !== undefined) {
            plans.set(root, { origin, target, anchor: rtl ? 'right' : 'left' });
            continue;
        }
        const seam = resolvePagePaneSeam(container, root, origins, transition.bounds, rtl);
        plans.set(root, { origin: collapsePagePaneSpan(seam), target, anchor: resolvePagePaneAnchor(seam, target) });
    }
    for (const root of transition.exiting) {
        const origin = origins.get(root);
        if (origin === undefined) continue;
        const seam = resolvePagePaneSeam(container, root, areas, bounds, rtl);
        plans.set(root, { origin, target: collapsePagePaneSpan(seam), anchor: resolvePagePaneAnchor(seam, origin) });
    }
    return plans;
};

const listPagePaneLayer = (elements: Iterable<Element>): HTMLElement[] => Array.from(elements).filter((element): element is HTMLElement => element instanceof HTMLElement);

const readPagePaneTiming = (container: HTMLElement) =>
    ({
        duration: readPagePaneDuration(container, '--motion-pane-reflow-duration'),
        easing: readPagePaneToken(container, '--motion-pane-ease') || 'ease-out',
        fill: 'both'
    }) satisfies KeyframeAnimationOptions;

const animatePagePaneLayers = (transition: PagePaneTransition, timing: KeyframeAnimationOptions): void => {
    const animating = (property: string): Set<Element | null> => new Set(transition.choreography.map((animation) => (animation.effect instanceof KeyframeEffect && animation.effect.getKeyframes().some((frame) => property in frame) ? animation.effect.target : null)));
    const animated = animating('translate');
    const lifted = animating('transform');
    const unanchored = animating('overflowAnchor');
    const layoutClocked = sharesPagePaneLayoutClock(transition);
    for (const [root, motion] of transition.layers) {
        const frames = listPagePaneLayer(root.children);
        const layers: Array<readonly [readonly HTMLElement[], readonly [number, number]]> = [
            [[root], motion.root],
            [frames, motion.frame],
            [frames.flatMap((frame) => listPagePaneLayer(frame.children)), motion.content]
        ];
        for (const [elements, [first, last]] of layers) {
            for (const element of elements) {
                if (animated.has(element) || [first, last].every((value) => Math.abs(value) <= PAGE_PANE_LAYOUT_TOLERANCE_PX)) continue;
                stagePagePaneAnimation(transition.choreography, element, [resolvePagePaneShiftFrame(first, null, layoutClocked), resolvePagePaneShiftFrame(last, null, layoutClocked)], timing);
            }
        }
        if (motion.lift.every((value) => Math.abs(value) <= PAGE_PANE_LAYOUT_TOLERANCE_PX)) continue;
        const liftFrames = motion.lift.map((offset) => ({ transform: `translateY(${String(offset)}px)` }));
        const clipped = frames.flatMap((frame) => {
            if (transition.ghostLayers.some((layer) => layer.viewport === frame)) return [frame];
            return frame.classList.contains(PAGE_PANE_OUTLET_CLASS) ? listPagePaneLayer(frame.children) : [];
        });
        for (const clip of clipped) {
            if (!unanchored.has(clip)) stagePagePaneAnimation(transition.choreography, clip, [{ overflowAnchor: 'none' }, { overflowAnchor: 'none' }], timing);
            for (const element of listPagePaneLayer(clip.children).filter((child) => !lifted.has(child))) {
                const composite = getComputedStyleStrict(element).transform === 'none' ? 'replace' : 'add';
                const lift = element.classList.contains('page-header-panel') ? (transition.rolls.get(root)?.timing ?? timing) : timing;
                stagePagePaneAnimation(transition.choreography, element, liftFrames, { ...lift, composite });
            }
        }
    }
};

const stagePagePaneItems = (transition: PagePaneTransition, laidOut: readonly HTMLElement[], timing: KeyframeAnimationOptions, crossfadeEasing: string): void => {
    const targets = new Map<HTMLElement, PagePaneItemPositions>();
    const anchored = new Map<HTMLElement, number>();
    for (const root of laidOut) {
        const anchor = transition.anchors.get(root);
        const top = anchor === undefined ? null : restorePagePaneScrollAnchor(root, anchor);
        if (top !== null) anchored.set(root, top);
        const origin = transition.items.get(root);
        if (origin !== undefined && origin.size > 0) targets.set(root, measurePagePaneTargetItems(root, origin));
    }
    const shrinking = new Set<HTMLElement>();
    for (const root of laidOut) {
        if (transition.liveOutlets.has(root)) continue;
        const before = transition.before.get(root);
        const after = transition.after.get(root);
        if (before === undefined || after === undefined || before.width <= after.width + PAGE_PANE_LAYOUT_TOLERANCE_PX) continue;
        holdPagePane(transition, root, before, 'roomy', before.width - after.width);
        shrinking.add(root);
    }
    if (shrinking.size > 0) dispatchPaneRelayout(transition.container.ownerDocument.defaultView);
    for (const root of shrinking) {
        const section = resolvePagePaneSection(root);
        const top = anchored.get(root);
        if (section !== null && top !== undefined && section.scrollTop !== top) transition.heldScrolls.set(section, { top, held: section.scrollTop });
    }
    animatePagePaneGhosts(transition, targets, timing, crossfadeEasing);
    const replicas = new Set(transition.ghostLayers.flatMap((layer) => Array.from(layer.ghosts.keys())));
    for (const [root, target] of targets) {
        const origin = transition.items.get(root);
        if (origin !== undefined) animatePagePaneItems(selectPagePaneItemsInView(root, origin, target), shrinking.has(root) ? measurePagePaneItems(root, target.keys()) : target, target, timing, transition.rolls.get(root)?.timing ?? timing, crossfadeEasing, transition.choreography, selectPagePaneItemsArriving(root, origin, target), replicas);
    }
};

const showsPagePaneChrome = (roots: Iterable<HTMLElement>): boolean => [...roots].some((root) => root.getAttribute(PAGE_PANE_CHROME_ATTRIBUTE) === 'true');

const stagePagePaneMotion = (transition: PagePaneTransition, roots: readonly HTMLElement[]): void => {
    const { container } = transition;
    const rtl = isRtl(container);
    const timing = readPagePaneTiming(container);
    const crossfadeEasing = readPagePaneToken(container, '--motion-pane-crossfade-ease') || 'ease-in-out';
    for (const [root, box] of transition.before) {
        if (root.isConnected && (!isPagePaneLaidOut(root) || root === transition.closing)) {
            transition.exiting.add(root);
            holdPagePane(transition, root, box, 'shown');
        }
    }
    const laidOut = listPagePaneRoots(container).filter((root) => roots.includes(root) && !transition.exiting.has(root) && isPagePaneLaidOut(root));
    for (const root of laidOut) holdPagePane(transition, root, null, 'sized');
    const chromeBefore = showsPagePaneChrome(transition.before.keys());
    const shownChrome = new Map(laidOut.map((root) => [root, transition.before.has(root) ? showsPagePaneChrome([root]) : chromeBefore]));
    applyPagePaneSplit(container, transition.exiting);
    const chromeAfter = showsPagePaneChrome(laidOut);
    for (const root of [...laidOut, ...transition.exiting]) {
        const chrome = root.getAttribute(PAGE_PANE_CHROME_ATTRIBUTE);
        const roll = transition.exiting.has(root) ? (chrome === 'true' && !chromeAfter ? 'up' : null) : chrome === 'leaving' ? 'up' : chrome === 'true' && !shownChrome.get(root) ? 'down' : null;
        const surface = roll === null ? null : dom.resolve(':scope > .page-pane-chrome > .page-pane-chrome__surface', root);
        const rolled = roll === null || surface === null ? null : stagePagePaneSurfaceRoll(transition.choreography, surface, roll, timing);
        if (rolled !== null) transition.rolls.set(root, rolled);
        if (roll === 'up') dom.resolve(':scope > .page-pane-chrome > .page-pane-chrome__controls', root)?.classList.add('u-hidden');
    }
    transition.after = measurePagePaneBoxes(laidOut, isPagePaneLaidOut);
    stagePagePaneLiveOutlets(transition, timing);
    dispatchPaneRelayout(container.ownerDocument.defaultView);
    stagePagePaneItems(transition, laidOut, timing, crossfadeEasing);
    transition.after = measurePagePaneBoxes(laidOut, isPagePaneLaidOut);
    const areas = resolvePagePaneAreas(container, transition.after, rtl);
    if (areas === null) return;
    const bounds = measureLayoutBox(container);
    const boxes = new Map([...transition.after, ...measurePagePaneBoxes(transition.exiting, isPagePaneDisplayed)]);
    const lifts = measurePagePaneOutletOffsets(transition.after);
    const plans = planPagePaneWindows(transition, areas, bounds, rtl);
    for (const [root, plan] of plans) {
        const box = boxes.get(root);
        const after = lifts.get(root);
        const strip = transition.rolls.get(root)?.height ?? 0;
        const lift: readonly [number, number] = transition.exiting.has(root) ? [0, -strip] : [after === undefined || transition.liveOutlets.has(root) ? 0 : (transition.outlets.get(root) ?? after - strip) - after, 0];
        const motion = box === undefined ? null : resolvePagePaneLayerMotion(box, plan.origin, plan.target, plan.anchor, bounds, rtl, lift);
        if (motion !== null) transition.layers.set(root, motion);
    }
    animatePagePaneLayers(transition, timing);
    animatePagePaneDividers(transition, plans, timing, rtl);
};

const isPagePaneAwaitingContent = (transition: PagePaneTransition, root: HTMLElement): boolean => !transition.before.has(root) && root.isConnected && !root.hidden && dom.resolve(PAGE_PANE_READY_SELECTOR, root) === null;

const failPagePaneMotion = (transition: PagePaneTransition, error: Error): void => {
    if (transitions.get(transition.container) !== transition) return;
    endPagePaneTransition(transition, false);
    if (!isAbortError(error)) errorHandler.error('PagePaneMotion', 'Pane transition failed', ensureError(error));
};

const startPagePaneAnimations = (transition: PagePaneTransition, duration: number, settle: number): void => {
    transition.deadline = transition.resources.setTimeout(() => endPagePaneTransition(transition), duration + settle + PAGE_PANE_CALM_LIMIT_MS);
    launchPagePaneAnimations([...listEnteringPageAnimations(transition), ...transition.choreography]);
    if (transition.closing !== null) dispatchPagePaneClosePresentation(transition.container);
    void Promise.all(transition.choreography.map((animation) => animation.finished))
        .then(() => {
            if (transitions.get(transition.container) === transition) transition.resources.setTimeout(() => endPagePaneTransition(transition), settle);
        })
        .catch((error: Error) => failPagePaneMotion(transition, error));
};

const playPagePaneAnimations = (transition: PagePaneTransition): void => {
    if (transition.finished || transition.phase !== 'preparing' || transitions.get(transition.container) !== transition) return;
    transition.phase = 'animating';
    transition.readiness?.disconnect();
    transition.readiness = null;
    if (transition.deadline !== null) transition.resources.clearTimeout(transition.deadline);
    transition.deadline = null;
    const timing = readPagePaneTiming(transition.container);
    const settle = readPagePaneDuration(transition.container, '--motion-pane-settle-duration');
    animatePagePaneLayers(transition, timing);
    for (const create of transition.deferred.splice(0)) holdPagePaneAnimation(transition.choreography, create());
    void awaitPagePaneCalm(transition)
        .then(() => {
            if (transitions.get(transition.container) === transition) startPagePaneAnimations(transition, timing.duration, settle);
        })
        .catch((error: Error) => failPagePaneMotion(transition, error));
};

const releasePagePaneEntrances = (transition: PagePaneTransition, waiting: Set<HTMLElement>): void => {
    const release = (): void => {
        for (const root of waiting) {
            if (!isPagePaneAwaitingContent(transition, root)) waiting.delete(root);
        }
        if (waiting.size > 0 || transition.phase !== 'preparing' || transitions.get(transition.container) !== transition) return;
        transition.readiness?.disconnect();
        transition.readiness = null;
        void awaitPagePaneCalm(transition)
            .then(() => {
                if (transitions.get(transition.container) === transition) playPagePaneAnimations(transition);
            })
            .catch((error) => failPagePaneMotion(transition, ensureError(error)));
    };
    transition.readiness = new MutationObserver(release);
    for (const root of waiting) transition.readiness.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
    release();
};

const choreographPagePanes = (transition: PagePaneTransition, roots: readonly HTMLElement[]): void => {
    const { container } = transition;
    const view = container.ownerDocument.defaultView;
    transition.resources.addEventListener(container.ownerDocument, 'visibilitychange', () => {
        if (container.ownerDocument.visibilityState === 'hidden') endPagePaneTransition(transition);
    });
    const abortTransition = (): void => endPagePaneTransition(transition, false);
    transition.resources.addEventListener(transition.controller.signal, 'abort', abortTransition, { once: true });
    stagePagePaneMotion(transition, roots);
    for (const animation of transition.choreography) void animation.finished.catch((error) => failPagePaneMotion(transition, ensureError(error)));
    if (view === null || transition.choreography.length === 0) {
        endPagePaneTransition(transition);
        return;
    }
    const settleGeometry = (): void => endPagePaneTransition(transition);
    for (const event of ['resize', INTERFACE_SCALE_CHANGED_EVENT, LOCALIZATION_CHANGED_EVENT]) transition.resources.addEventListener(view, event, settleGeometry);
    transition.resources.addEventListener(container.ownerDocument, 'fullscreenchange', settleGeometry);
    const waiting = new Set(Array.from(transition.after.keys()).filter((root) => isPagePaneAwaitingContent(transition, root)));
    transition.phase = 'preparing';
    transition.deadline = transition.resources.setTimeout(
        () => {
            try {
                playPagePaneAnimations(transition);
            } catch (error) {
                failPagePaneMotion(transition, ensureError(error));
            }
        },
        readPagePaneDuration(container, '--motion-pane-ready-timeout') + 2 * PAGE_PANE_CALM_LIMIT_MS
    );
    void awaitPagePaneCalm(transition)
        .then(() => {
            if (transition.phase !== 'preparing' || transitions.get(container) !== transition) return;
            if (waiting.size > 0) releasePagePaneEntrances(transition, waiting);
            else playPagePaneAnimations(transition);
        })
        .catch((error: Error) => failPagePaneMotion(transition, error));
};

export { choreographPagePanes, playPagePaneAnimations };
