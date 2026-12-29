/* SoAI - Pane workspace motion state, geometry and layout holds [frontend/assets/ts/core/pagepanes/motionStage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { paneSizing } from '@core/pagepanes/resizeLayout.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { cancelPagePaneAnimations, stagePagePaneAnimation, type PagePaneSurfaceRoll } from '@core/pagepanes/motionAnimations.ts';
import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { dom } from '@core/dom/dom.ts';
import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureLayoutBox, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { dispatchPaneRelayout } from '@core/layout/paneRelayout.ts';
import { measurePagePaneItemOrigin, resolvePagePaneSection, restorePagePaneScrollAnchor, type PagePaneItemPositions, type PagePaneScrollAnchor } from '@core/pagepanes/motionContent.ts';
import type { PagePaneLayerMotion } from '@core/pagepanes/motionWindows.ts';

type PagePaneTransitionPhase = 'frozen' | 'preparing' | 'animating';
type PagePaneHeldState = 'shown' | 'sized' | 'roomy' | 'reflowing' | 'gone';

interface PagePaneGhostLayer {
    readonly element: HTMLElement;
    readonly viewport: HTMLElement;
    readonly viewportHeight: number;
    readonly root: HTMLElement;
    readonly left: number;
    readonly top: number;
    readonly ghosts: Map<HTMLElement, HTMLElement>;
}

interface PagePaneHeldScroll {
    readonly top: number;
    readonly held: number;
}

interface PagePaneLiveOutlet {
    readonly element: HTMLElement;
    readonly section: HTMLElement;
    readonly top: number;
    readonly topOffset: number;
    readonly viewportUnits: Keyframe;
}

interface PagePaneTransition {
    readonly container: HTMLElement;
    readonly bounds: GeometryBox;
    readonly before: ReadonlyMap<HTMLElement, GeometryBox>;
    readonly outlets: ReadonlyMap<HTMLElement, number>;
    readonly liveOutlets: ReadonlyMap<HTMLElement, PagePaneLiveOutlet>;
    readonly items: ReadonlyMap<HTMLElement, PagePaneItemPositions>;
    readonly anchors: ReadonlyMap<HTMLElement, PagePaneScrollAnchor>;
    readonly heldScrolls: Map<HTMLElement, PagePaneHeldScroll>;
    after: ReadonlyMap<HTMLElement, GeometryBox>;
    readonly holds: Set<HTMLElement>;
    readonly dividers: Map<HTMLElement, readonly [HTMLElement, HTMLElement]>;
    readonly presenceSuspended: boolean;
    readonly choreography: Animation[];
    readonly deferred: Array<() => Animation>;
    readonly exiting: Set<HTMLElement>;
    readonly layers: Map<HTMLElement, PagePaneLayerMotion>;
    readonly rolls: Map<HTMLElement, PagePaneSurfaceRoll>;
    readonly ghostLayers: PagePaneGhostLayer[];
    readonly closing: HTMLElement | null;
    readonly settled: Set<(completed: boolean) => void>;
    readonly controller: AbortController;
    readonly resources: ResourceTracker;
    readonly previousSplit: boolean | undefined;
    finished: boolean;
    phase: PagePaneTransitionPhase;
    readiness: MutationObserver | null;
    deadline: number | null;
}

const PAGE_PANE_CHROME_ATTRIBUTE = 'data-pane-chrome';
const PAGE_PANE_SPLIT_ATTRIBUTE = 'data-pane-split';
const PAGE_PANE_HELD_ATTRIBUTE = 'data-pane-held';
const PAGE_PANE_RESERVE_ATTRIBUTE = 'data-pane-reserve';
const PAGE_PANE_RESTORING_ATTRIBUTE = 'data-pane-restoring';
const PAGE_PANE_LAYOUT_TOLERANCE_PX = 0.5;
const PAGE_PANE_CLOSE_PRESENTATION_EVENT = 'soai:pane:close-presentation';

const transitions = new WeakMap<HTMLElement, PagePaneTransition>();
const splitTargets = new WeakMap<HTMLElement, boolean>();

const isPagePaneVisuallyClosing = (root: HTMLElement): boolean => {
    if (root.getAttribute(PAGE_PANE_HELD_ATTRIBUTE) === 'gone') return true;
    const transition = root.parentElement ? transitions.get(root.parentElement) : undefined;
    return transition?.closing === root && transition.phase === 'animating';
};

const dispatchPagePaneClosePresentation = (container: HTMLElement): void => {
    container.ownerDocument.defaultView?.dispatchEvent(new Event(PAGE_PANE_CLOSE_PRESENTATION_EVENT));
};

const isPagePanePresent = (root: HTMLElement): boolean => !root.hidden && root.getAttribute(PAGE_PANE_HELD_ATTRIBUTE) !== 'gone';

const listPagePaneRoots = (container: HTMLElement): HTMLElement[] => Array.from(container.children).filter((child): child is HTMLElement => child instanceof HTMLElement && child.classList.contains('page-pane'));

const applyPagePaneSplit = (container: HTMLElement, deferred: ReadonlySet<HTMLElement> | null = null): void => {
    const reserved = container.hasAttribute(PAGE_PANE_RESERVE_ATTRIBUTE);
    const transition = transitions.get(container);
    const roots = listPagePaneRoots(container);
    const present = roots.filter(isPagePanePresent);
    const projected = transition ? present.filter((root) => root !== transition.closing && !transition.exiting.has(root)) : present;
    paneSizing.get(container)?.project(projected, reserved || transition !== undefined);
    if (!splitTargets.has(container) && !reserved) return;
    const split = reserved || (splitTargets.get(container) === true && present.length > 1);
    if (container.getAttribute(PAGE_PANE_SPLIT_ATTRIBUTE) !== String(split)) container.setAttribute(PAGE_PANE_SPLIT_ATTRIBUTE, String(split));
    for (const root of roots) {
        const shown = root.getAttribute(PAGE_PANE_CHROME_ATTRIBUTE);
        const chrome = split && !root.hidden ? 'true' : transition?.holds.has(root) === true && (shown === 'true' || shown === 'leaving') ? 'leaving' : 'false';
        if (!deferred?.has(root) && shown !== chrome) root.setAttribute(PAGE_PANE_CHROME_ATTRIBUTE, chrome);
    }
};

const readPagePaneToken = (container: HTMLElement, property: string): string => getComputedStyleStrict(container.ownerDocument.documentElement).getPropertyValue(property).trim();

const readPagePaneDuration = (container: HTMLElement, property: string): number => parseMaxCssDurationMs(readPagePaneToken(container, property));

const isPagePaneDisplayed = (root: HTMLElement): boolean => {
    if (!root.isConnected) return false;
    const style = getComputedStyleStrict(root);
    return style.display !== 'none' && style.visibility !== 'hidden';
};

const isPagePaneLaidOut = (root: HTMLElement): boolean => root.isConnected && !root.hidden;

const measurePagePaneBoxes = (roots: Iterable<HTMLElement>, include: (root: HTMLElement) => boolean): Map<HTMLElement, GeometryBox> => {
    const boxes = new Map<HTMLElement, GeometryBox>();
    for (const root of roots) {
        if (!include(root)) continue;
        const box = measureLayoutBox(root);
        if (box.width > 0 && box.height > 0) boxes.set(root, box);
    }
    return boxes;
};

const PAGE_PANE_OUTLET_CLASS = 'page-pane-outlet';

const PAGE_PANE_VIEWPORT_UNIT_PROPERTIES = ['--ui-viewport-width-unit', '--ui-viewport-height-unit', '--ui-viewport-small-height-unit', '--ui-viewport-dynamic-height-unit'];

const PAGE_PANE_VIEWPORT_SWITCH_OFFSET = 0.5;

const stepPagePaneViewport = (origin: Keyframe, target: Keyframe): Keyframe[] => [{ ...origin, easing: 'step-end' }, { ...target, offset: PAGE_PANE_VIEWPORT_SWITCH_OFFSET }, target];

const measurePagePaneLiveOutlet = (root: HTMLElement, box: GeometryBox): PagePaneLiveOutlet | null => {
    const section = resolvePagePaneSection(root);
    const outlet = section?.parentElement;
    if (!section?.hasAttribute('data-pane-live-reflow') || !outlet) return null;
    const sectionStyle = getComputedStyleStrict(section);
    return {
        element: outlet,
        section,
        top: measureLayoutBox(outlet).top - box.top,
        topOffset: parsePositiveCssPixelValue(getComputedStyleStrict(outlet).getPropertyValue('--layout-top-offset'), 0),
        viewportUnits: Object.fromEntries(PAGE_PANE_VIEWPORT_UNIT_PROPERTIES.map((property) => [property, sectionStyle.getPropertyValue(property).trim()]))
    };
};

const measurePagePaneOutletOffsets = (boxes: ReadonlyMap<HTMLElement, GeometryBox>): Map<HTMLElement, number> => {
    const offsets = new Map<HTMLElement, number>();
    for (const [root, box] of boxes) {
        const section = resolvePagePaneSection(root);
        if (section !== null) offsets.set(root, measurePagePaneItemOrigin(section).top - box.top);
    }
    return offsets;
};

const PAGE_PANE_HELD_PROPERTIES = ['--page-pane-held-left', '--page-pane-held-top', '--page-pane-held-width', '--page-pane-held-height', '--page-pane-held-room', '--page-pane-held-section-padding'];

const holdPagePane = (transition: PagePaneTransition, root: HTMLElement, box: GeometryBox | null, state: PagePaneHeldState, room = 0): void => {
    const section = room > 0 ? resolvePagePaneSection(root) : null;
    const padding = section === null ? 0 : Number.parseFloat(getComputedStyleStrict(section).paddingInlineEnd);
    const values = box === null ? [0, 0, 0, 0] : [box.left - transition.bounds.left, box.top - transition.bounds.top, box.width, box.height];
    dom.setStyles(root, Object.fromEntries(PAGE_PANE_HELD_PROPERTIES.map((property, index) => [property, `${String([...values, room, padding + room][index])}px`])));
    root.setAttribute(PAGE_PANE_HELD_ATTRIBUTE, state);
    transition.holds.add(root);
};

const sharesPagePaneLayoutClock = (transition: PagePaneTransition): boolean => Array.from(transition.holds).some((root) => root.getAttribute(PAGE_PANE_HELD_ATTRIBUTE) === 'reflowing');

const stagePagePaneLiveOutlets = (transition: PagePaneTransition, timing: KeyframeAnimationOptions): void => {
    for (const [root, origin] of transition.liveOutlets) {
        const before = transition.before.get(root);
        const after = transition.after.get(root);
        if (before === undefined || after === undefined) continue;
        const target = measurePagePaneLiveOutlet(root, after);
        if (target === null || origin.element !== target.element) continue;
        const start = origin.top + origin.topOffset - target.topOffset;
        if (Math.abs(before.width - after.width) <= PAGE_PANE_LAYOUT_TOLERANCE_PX && Math.abs(start - target.top) <= PAGE_PANE_LAYOUT_TOLERANCE_PX) continue;
        const held = before.width > after.width ? before : after;
        const originRoom = `${held.width - before.width}px`;
        const targetRoom = `${held.width - after.width}px`;
        holdPagePane(transition, root, held, 'reflowing');
        stagePagePaneAnimation(
            transition.choreography,
            target.element,
            [
                { '--page-pane-held-room': originRoom, '--page-pane-outlet-block-start': `${start}px` },
                { '--page-pane-held-room': targetRoom, '--page-pane-outlet-block-start': `${target.top}px` }
            ],
            timing
        );
        stagePagePaneAnimation(transition.choreography, target.element, stepPagePaneViewport({ '--page-pane-viewport-room': originRoom }, { '--page-pane-viewport-room': targetRoom }), timing);
        stagePagePaneAnimation(transition.choreography, target.section, [origin.viewportUnits, target.viewportUnits], timing);
    }
};

const releasePagePaneHolds = (transition: PagePaneTransition): void => {
    const failures: Error[] = [];
    for (const root of transition.holds) {
        runCleanupStepCollectingFailure(() => dom.setStyles(root, Object.fromEntries(PAGE_PANE_HELD_PROPERTIES.map((property) => [property, null]))), failures);
        runCleanupStepCollectingFailure(() => {
            if (root.getAttribute(PAGE_PANE_HELD_ATTRIBUTE) !== 'gone') root.removeAttribute(PAGE_PANE_HELD_ATTRIBUTE);
        }, failures);
    }
    transition.holds.clear();
    throwCollectedCleanupFailures(failures);
};

const endPagePaneTransition = (transition: PagePaneTransition, completed = true): void => {
    if (transition.finished) return;
    transition.finished = true;
    const failures: Error[] = [];
    runCleanupStepCollectingFailure(() => transition.controller.abort(), failures);
    void transition.resources.dispose().catch((error) => errorHandler.warn('PagePaneMotion', 'Motion resource cleanup failed', ensureError(error)));
    runCleanupStepCollectingFailure(() => transition.readiness?.disconnect(), failures);
    transition.readiness = null;
    if (transition.deadline !== null) transition.resources.clearTimeout(transition.deadline);
    transition.deadline = null;
    cancelPagePaneAnimations(transition.choreography, failures);
    transition.deferred.length = 0;
    for (const divider of transition.dividers.keys()) divider.removeAttribute('data-pane-divider-moving');
    transition.dividers.clear();
    if (completed && transition.closing !== null && !transition.closing.hidden) transition.closing.setAttribute(PAGE_PANE_HELD_ATTRIBUTE, 'gone');
    if (!completed && transition.closing !== null) {
        transition.closing.removeAttribute(PAGE_PANE_HELD_ATTRIBUTE);
        if (transition.previousSplit === undefined) splitTargets.delete(transition.container);
        else splitTargets.set(transition.container, transition.previousSplit);
    }
    const resized = transition.holds.size > 0;
    runCleanupStepCollectingFailure(() => releasePagePaneHolds(transition), failures);
    for (const [section, scroll] of transition.heldScrolls) {
        runCleanupStepCollectingFailure(() => {
            if (section.scrollTop === scroll.held) section.scrollTop = scroll.top;
        }, failures);
    }
    transition.heldScrolls.clear();
    if (!transition.presenceSuspended) transition.container.removeAttribute('data-presence-suspended');
    if (resized) runCleanupStepCollectingFailure(() => dispatchPaneRelayout(transition.container.ownerDocument.defaultView), failures);
    transition.exiting.clear();
    transition.layers.clear();
    for (const layer of transition.ghostLayers.splice(0)) runCleanupStepCollectingFailure(() => layer.viewport.remove(), failures);
    if (transitions.get(transition.container) === transition) transitions.delete(transition.container);
    if (!transitions.has(transition.container)) runCleanupStepCollectingFailure(() => applyPagePaneSplit(transition.container), failures);
    if (!completed) {
        for (const [root, anchor] of transition.anchors) {
            runCleanupStepCollectingFailure(() => {
                restorePagePaneScrollAnchor(root, anchor);
            }, failures);
        }
    }
    if (transition.closing !== null) runCleanupStepCollectingFailure(() => dispatchPagePaneClosePresentation(transition.container), failures);
    for (const settled of [...transition.settled]) runCleanupStepCollectingFailure(() => settled(completed && failures.length === 0), failures);
    transition.settled.clear();
    throwCollectedCleanupFailures(failures);
};

export { PAGE_PANE_CHROME_ATTRIBUTE, PAGE_PANE_CLOSE_PRESENTATION_EVENT, PAGE_PANE_HELD_ATTRIBUTE, PAGE_PANE_LAYOUT_TOLERANCE_PX, PAGE_PANE_RESERVE_ATTRIBUTE, PAGE_PANE_RESTORING_ATTRIBUTE, PAGE_PANE_OUTLET_CLASS, applyPagePaneSplit, dispatchPagePaneClosePresentation, endPagePaneTransition, holdPagePane, isPagePaneDisplayed, isPagePaneLaidOut, isPagePanePresent, isPagePaneVisuallyClosing, listPagePaneRoots, measurePagePaneBoxes, measurePagePaneLiveOutlet, measurePagePaneOutletOffsets, readPagePaneDuration, readPagePaneToken, releasePagePaneHolds, sharesPagePaneLayoutClock, splitTargets, stagePagePaneLiveOutlets, transitions };
export type { PagePaneGhostLayer, PagePaneTransition };
