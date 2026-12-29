/* SoAI - Layout item glide for panes whose content reflows during pane motion [frontend/assets/ts/core/pagepanes/motionContent.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { CHECKERBOARD_CLASS_NAMES } from '@core/dom/checkerboardAssignment.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureLayoutBox, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { stagePagePaneAnimation, stagePagePaneCrossfade } from '@core/pagepanes/motionAnimations.ts';

interface PagePaneItemBox {
    readonly x: number;
    readonly y: number;
    readonly width: number;
    readonly height: number;
    readonly checkerboardSignature: string;
}

type PagePaneItemPositions = ReadonlyMap<HTMLElement, PagePaneItemBox>;

const PAGE_PANE_SECTION_SELECTOR = ':scope > .page-pane-outlet > [data-section]';

const resolvePagePaneSection = (root: HTMLElement): HTMLElement | null => {
    const section = dom.resolve(PAGE_PANE_SECTION_SELECTOR, root);
    return section instanceof HTMLElement ? section : null;
};
const PAGE_PANE_ITEM_DEPTH = 6;
const PAGE_PANE_ITEM_LIMIT = 240;
const PAGE_PANE_ITEM_TOLERANCE_PX = 0.5;

const isPagePaneItemContainer = (display: string): boolean => display === 'grid' || display === 'inline-grid';

const PAGE_PANE_ITEM_TRANSPARENT = 'rgba(0, 0, 0, 0)';

const isPagePaneItemSurface = (style: CSSStyleDeclaration): boolean => style.backgroundColor !== PAGE_PANE_ITEM_TRANSPARENT || style.backgroundImage !== 'none' || style.boxShadow !== 'none' || style.backdropFilter !== 'none' || ['Top', 'Right', 'Bottom', 'Left'].some((side) => Number.parseFloat(style.getPropertyValue(`border-${side.toLowerCase()}-width`)) > 0);

const listPagePaneItemCandidates = (elements: Iterable<Element>): HTMLElement[] =>
    Array.from(elements).flatMap((element) => {
        if (!(element instanceof HTMLElement)) return [];
        const display = getComputedStyleStrict(element).display;
        if (display === 'none') return [];
        return display === 'contents' ? listPagePaneItemCandidates(element.children) : [element];
    });

const hasPagePaneItemText = (element: HTMLElement): boolean => Array.from(element.childNodes).some((node) => node instanceof Text && (node.textContent ?? '').trim() !== '');

const isPagePaneItemWrapper = (element: HTMLElement): boolean => !isPagePaneItemSurface(getComputedStyleStrict(element)) && !hasPagePaneItemText(element) && listPagePaneItemCandidates(element.children).some((child) => isPagePaneItemSurface(getComputedStyleStrict(child)));

const collectPagePaneFramedItems = (frame: HTMLElement, items: HTMLElement[]): boolean => {
    const framed: HTMLElement[] = [];
    if (!collectPagePaneItemLevel(frame.children, 1, framed) || framed.length < 2) return false;
    items.push(...framed.slice(0, Math.max(0, PAGE_PANE_ITEM_LIMIT - items.length)));
    return true;
};

const collectPagePaneGridItems = (elements: Iterable<Element>, items: HTMLElement[]): void => {
    const candidates = listPagePaneItemCandidates(elements);
    for (const child of candidates) {
        if (items.length >= PAGE_PANE_ITEM_LIMIT) return;
        if (isPagePaneItemWrapper(child)) collectPagePaneGridItems(child.children, items);
        else if (candidates.length > 1 || !collectPagePaneFramedItems(child, items)) items.push(child);
    }
};

const collectPagePaneItemLevel = (elements: Iterable<Element>, depth: number, items: HTMLElement[]): boolean => {
    const leaves: HTMLElement[] = [];
    let found = false;
    for (const child of listPagePaneItemCandidates(elements)) {
        if (collectPagePaneItems(child, depth, items)) found = true;
        else leaves.push(child);
    }
    if (found) items.push(...leaves.slice(0, Math.max(0, PAGE_PANE_ITEM_LIMIT - items.length)));
    return found;
};

const PAGE_PANE_ITEM_ROW_RUN = 3;

const countPagePaneItemRowSiblings = (element: HTMLElement, advance: (sibling: Element) => Element | null): number => {
    let run = 0;
    for (let sibling = advance(element); sibling instanceof HTMLElement && sibling.className === element.className && run < PAGE_PANE_ITEM_ROW_RUN; sibling = advance(sibling)) run += 1;
    return run;
};

const isPagePaneItemRow = (element: HTMLElement): boolean => 1 + countPagePaneItemRowSiblings(element, (sibling) => sibling.previousElementSibling) + countPagePaneItemRowSiblings(element, (sibling) => sibling.nextElementSibling) >= PAGE_PANE_ITEM_ROW_RUN;

const collectPagePaneItems = (element: HTMLElement, depth: number, items: HTMLElement[]): boolean => {
    if (items.length >= PAGE_PANE_ITEM_LIMIT) return false;
    const style = getComputedStyleStrict(element);
    if (isPagePaneItemSurface(style)) return false;
    if (isPagePaneItemContainer(style.display) && isPagePaneItemRow(element)) {
        items.push(element);
        return true;
    }
    if (isPagePaneItemContainer(style.display)) {
        collectPagePaneGridItems(element.children, items);
        return element.children.length > 0;
    }
    return depth < PAGE_PANE_ITEM_DEPTH && collectPagePaneItemLevel(element.children, depth + 1, items);
};

const measurePagePaneItemOrigin = (section: Element): { readonly left: number; readonly top: number } => {
    const box = measureLayoutBox(section);
    const style = getComputedStyleStrict(section);
    return { left: style.direction === 'rtl' ? box.right : box.left, top: box.top + Number.parseFloat(style.borderTopWidth) + Number.parseFloat(style.paddingTop) };
};

const readPagePaneItemCheckerboardSignature = (item: HTMLElement): string =>
    [item, ...dom.resolveAll('.checkerboard-light, .checkerboard-dark', item)]
        .map((element) =>
            Array.from(CHECKERBOARD_CLASS_NAMES)
                .filter((className) => element.classList.contains(className))
                .join(' ')
        )
        .join('|');

const measurePagePaneItems = (root: HTMLElement, items: Iterable<HTMLElement> | null = null): Map<HTMLElement, PagePaneItemBox> => {
    const positions = new Map<HTMLElement, PagePaneItemBox>();
    const section = resolvePagePaneSection(root);
    if (section === null) return positions;
    const origin = measurePagePaneItemOrigin(section);
    let candidates: Iterable<HTMLElement> | null = items;
    if (candidates === null) {
        const collected: HTMLElement[] = [];
        if (!collectPagePaneItemLevel(section.children, 1, collected)) collected.push(...listPagePaneItemCandidates(section.children));
        candidates = collected;
    }
    for (const item of candidates) {
        if (!item.isConnected) continue;
        const box = measureLayoutBox(item);
        if (box.width > 0 && box.height > 0) positions.set(item, { x: box.left - origin.left, y: box.top - origin.top, width: box.width, height: box.height, checkerboardSignature: readPagePaneItemCheckerboardSignature(item) });
    }
    return positions;
};

const measurePagePaneTargetItems = (root: HTMLElement, origin: PagePaneItemPositions): PagePaneItemPositions => {
    const candidates = measurePagePaneItems(root);
    const existing = Array.from(origin.keys());
    const target = new Map(Array.from(candidates).filter(([item]) => origin.has(item)));
    const missing = existing.filter((item) => !target.has(item));
    for (const [item, box] of measurePagePaneItems(root, missing)) target.set(item, box);
    for (const [item, box] of candidates) {
        if (target.size >= PAGE_PANE_ITEM_LIMIT) break;
        if (!origin.has(item) && !existing.some((previous) => previous.contains(item) || item.contains(previous))) target.set(item, box);
    }
    return target;
};

const isPagePaneItemInView = (box: PagePaneItemBox, top: number, bottom: number): boolean => box.y < bottom && box.y + box.height > top;

const resolvePagePaneItemView = (root: HTMLElement): { readonly top: number; readonly bottom: number } | null => {
    const section = resolvePagePaneSection(root);
    if (section === null) return null;
    const anchor = measurePagePaneItemOrigin(section).top;
    const view = measureLayoutBox(section);
    return { top: view.top - anchor, bottom: view.bottom - anchor };
};

const selectPagePaneItemsInView = (root: HTMLElement, origin: PagePaneItemPositions, target: PagePaneItemPositions): PagePaneItemPositions => {
    const view = resolvePagePaneItemView(root);
    if (view === null) return origin;
    return new Map(
        Array.from(origin).filter(([item, start]) => {
            const end = target.get(item);
            return isPagePaneItemInView(start, view.top, view.bottom) || (end !== undefined && isPagePaneItemInView(end, view.top, view.bottom));
        })
    );
};

const selectPagePaneItemsArriving = (root: HTMLElement, origin: PagePaneItemPositions, target: PagePaneItemPositions): ReadonlySet<HTMLElement> => {
    const view = resolvePagePaneItemView(root);
    if (view === null) return new Set();
    return new Set(
        Array.from(target).flatMap(([item, end]) => {
            const start = origin.get(item);
            return (start === undefined || !isPagePaneItemInView(start, view.top, view.bottom)) && isPagePaneItemInView(end, view.top, view.bottom) ? [item] : [];
        })
    );
};

interface PagePaneScrollAnchor {
    readonly item: HTMLElement;
    readonly y: number;
}

const isPagePaneItemPinned = (item: HTMLElement): boolean => ['sticky', 'fixed'].includes(getComputedStyleStrict(item).position);

interface PagePaneGlassCover {
    readonly surfaces: readonly HTMLElement[];
    readonly boxes: readonly GeometryBox[];
}

const measurePagePaneGlassCover = (section: HTMLElement, items: readonly HTMLElement[]): PagePaneGlassCover => {
    const view = measureLayoutBox(section);
    const bandHeight = parsePositiveCssPixelValue(getComputedStyleStrict(section).getPropertyValue('--layout-top-offset'), 0);
    const boxes: GeometryBox[] = [{ ...view, y: view.top, bottom: view.top + bandHeight, height: bandHeight }];
    const surfaces: HTMLElement[] = [];
    const pinned = items
        .filter(isPagePaneItemPinned)
        .map((item) => ({ item, box: measureLayoutBox(item) }))
        .sort((first, second) => first.box.top - second.box.top);
    for (const { item, box } of pinned) {
        if (!boxes.some((glass) => glass.left < box.right && glass.right > box.left && box.top <= glass.bottom + PAGE_PANE_ITEM_TOLERANCE_PX)) continue;
        boxes.push(box);
        surfaces.push(item);
    }
    return { surfaces, boxes };
};

const isPagePaneBoxUnderGlass = (box: GeometryBox, cover: PagePaneGlassCover): boolean => cover.boxes.some((glass) => glass.height > PAGE_PANE_ITEM_TOLERANCE_PX && box.top < glass.bottom - PAGE_PANE_ITEM_TOLERANCE_PX && box.bottom > glass.top && box.left < glass.right && box.right > glass.left);

const isPagePaneBoxOnScreen = (box: GeometryBox, viewport: GeometryBox): boolean => box.right > viewport.left && box.left < viewport.right && box.bottom > viewport.top && box.top < viewport.bottom;

const selectPagePaneGhostItems = (section: HTMLElement, items: Iterable<HTMLElement>, viewport: GeometryBox): HTMLElement[] => {
    const candidates = Array.from(items);
    const cover = measurePagePaneGlassCover(section, candidates);
    const excluded = new Set(
        candidates.filter((item) => {
            if (cover.surfaces.some((surface) => surface.contains(item))) return false;
            const box = measureLayoutBox(item);
            return !isPagePaneBoxOnScreen(box, viewport) || isPagePaneBoxUnderGlass(box, cover);
        })
    );
    const isInExcludedItem = (item: HTMLElement): boolean => {
        for (let ancestor = item.parentElement; ancestor !== null && ancestor !== section; ancestor = ancestor.parentElement) if (excluded.has(ancestor)) return true;
        return false;
    };
    return candidates.filter((item) => !excluded.has(item) && !isInExcludedItem(item));
};

const capturePagePaneScrollAnchor = (root: HTMLElement, items: PagePaneItemPositions): PagePaneScrollAnchor | null => {
    const section = resolvePagePaneSection(root);
    const view = resolvePagePaneItemView(root);
    if (section === null || view === null || section.scrollTop <= 0) return null;
    const rank = (box: PagePaneItemBox): number => (box.y >= view.top || (view.top - box.y) * 2 < box.height ? Math.abs(box.y) : 2 * view.bottom - box.y);
    let anchor: PagePaneScrollAnchor | null = null;
    let anchorRank = Number.POSITIVE_INFINITY;
    for (const [item, box] of items) {
        if (box.y + box.height <= 0 || box.y >= view.bottom || rank(box) >= anchorRank - PAGE_PANE_ITEM_TOLERANCE_PX || isPagePaneItemPinned(item)) continue;
        anchor = { item, y: box.y };
        anchorRank = rank(box);
    }
    return anchor;
};

const restorePagePaneScrollAnchor = (root: HTMLElement, anchor: PagePaneScrollAnchor): number | null => {
    const section = resolvePagePaneSection(root);
    const now = measurePagePaneItems(root, [anchor.item]).get(anchor.item);
    if (section === null || now === undefined) return null;
    if (Math.abs(now.y - anchor.y) > PAGE_PANE_ITEM_TOLERANCE_PX) section.scrollTop += now.y - anchor.y;
    return section.scrollTop;
};

const PAGE_PANE_RESIZE_TOLERANCE_PX = 1;

const resolvePagePaneItemScale = (box: PagePaneItemBox, reference: PagePaneItemBox): string => `${String(box.width / reference.width)} ${String(box.height / reference.height)}`;

const PAGE_PANE_ITEM_DISTORTION_LIMIT = 1.25;

const isPagePaneItemMorphable = (start: PagePaneItemBox, end: PagePaneItemBox): boolean => {
    const width = end.width / start.width;
    const height = end.height / start.height;
    return Math.max(width / height, height / width) <= PAGE_PANE_ITEM_DISTORTION_LIMIT;
};

const shouldCrossfadePagePaneItem = (start: PagePaneItemBox, end: PagePaneItemBox): boolean => Math.abs(start.width - end.width) > PAGE_PANE_RESIZE_TOLERANCE_PX || Math.abs(start.height - end.height) > PAGE_PANE_RESIZE_TOLERANCE_PX || start.checkerboardSignature !== end.checkerboardSignature;

const readPagePaneItemOpacity = (item: HTMLElement): number => {
    let opacity = Number.parseFloat(getComputedStyleStrict(item).opacity);
    for (const animation of item.getAnimations()) {
        if (!(animation.effect instanceof KeyframeEffect) || !Number.isFinite(animation.effect.getComputedTiming().endTime)) continue;
        const frame = animation.effect.getKeyframes().findLast((keyframe) => keyframe['opacity'] !== undefined);
        if (frame === undefined || frame.computedOffset !== 1) continue;
        const target = Number(frame['opacity']);
        if (Number.isFinite(target)) opacity = target;
    }
    return opacity;
};

const measurePagePaneItemPresence = (item: HTMLElement): ReadonlyMap<HTMLElement, number> => {
    const elements = item.classList.contains('page-header-panel') ? Array.from(item.children).filter((element): element is HTMLElement => element instanceof HTMLElement && !element.classList.contains('header-hit-area')) : [item];
    return new Map(elements.map((element) => [element, readPagePaneItemOpacity(element)]));
};

const animatePagePaneItemPresence = (elements: ReadonlyMap<HTMLElement, number>, timing: KeyframeAnimationOptions, crossfadeEasing: string, animations: Animation[]): void => {
    for (const [element, opacity] of elements) stagePagePaneCrossfade(animations, element, [0, opacity, opacity], timing, crossfadeEasing);
};

const animatePagePaneItemArrival = (elements: ReadonlyMap<HTMLElement, number>, timing: KeyframeAnimationOptions, crossfadeEasing: string, animations: Animation[]): void => {
    for (const [element, opacity] of elements) stagePagePaneAnimation(animations, element, [{ opacity: 0 }, { opacity }], { ...timing, easing: crossfadeEasing });
};

const animatePagePaneItems = (origin: PagePaneItemPositions, current: PagePaneItemPositions, target: PagePaneItemPositions, timing: KeyframeAnimationOptions, headerTiming: KeyframeAnimationOptions, crossfadeEasing: string, animations: Animation[], arriving: ReadonlySet<HTMLElement> = new Set(), replicas: ReadonlySet<HTMLElement> = new Set()): void => {
    const emptyPresence = new Map<HTMLElement, number>();
    const plans = Array.from(origin).flatMap(([item, start]) => {
        const end = target.get(item);
        const now = current.get(item);
        if (end === undefined || now === undefined) return [];
        return [{ item, start, end, now, rtl: getComputedStyleStrict(item).direction === 'rtl', presence: replicas.has(item) || arriving.has(item) ? measurePagePaneItemPresence(item) : emptyPresence }];
    });
    const arrivals = Array.from(arriving)
        .filter((item) => !origin.has(item) && target.has(item))
        .map(measurePagePaneItemPresence);
    for (const { item, start, end, now, rtl, presence } of plans) {
        const header = item.classList.contains('page-header-panel');
        if (arriving.has(item) && !replicas.has(item)) {
            animatePagePaneItemArrival(presence, timing, crossfadeEasing, animations);
            continue;
        }
        if (replicas.has(item)) {
            animatePagePaneItemPresence(presence, timing, crossfadeEasing, animations);
            if (header && Math.abs(start.height - end.height) > PAGE_PANE_ITEM_TOLERANCE_PX) {
                stagePagePaneAnimation(
                    animations,
                    item,
                    [
                        { scale: `1 ${String(start.height / now.height)}`, transformOrigin: 'left top' },
                        { scale: `1 ${String(end.height / now.height)}`, transformOrigin: 'left top' }
                    ],
                    { ...timing, pseudoElement: '::before' }
                );
                stagePagePaneAnimation(animations, item, [{ translate: `0 ${String(start.height - now.height)}px` }, { translate: `0 ${String(end.height - now.height)}px` }], { ...timing, pseudoElement: '::after' });
            }
        }
        if (!header && shouldCrossfadePagePaneItem(start, end) && isPagePaneItemMorphable(start, end)) {
            stagePagePaneAnimation(
                animations,
                item,
                [
                    { translate: `${String(start.x - now.x)}px ${String(start.y - now.y)}px`, scale: resolvePagePaneItemScale(start, now), transformOrigin: 'left top' },
                    { translate: `${String(end.x - now.x)}px ${String(end.y - now.y)}px`, scale: resolvePagePaneItemScale(end, now), transformOrigin: 'left top' }
                ],
                timing
            );
            continue;
        }
        const inlineStart = (box: PagePaneItemBox): number => (rtl ? box.x + box.width : box.x);
        const shifts = [inlineStart(start) - inlineStart(now), start.y - now.y, inlineStart(end) - inlineStart(now), end.y - now.y];
        if (!shifts.every((value) => Math.abs(value) <= PAGE_PANE_ITEM_TOLERANCE_PX)) stagePagePaneAnimation(animations, item, [{ translate: `${String(shifts[0])}px ${String(shifts[1])}px` }, { translate: `${String(shifts[2])}px ${String(shifts[3])}px` }], header ? headerTiming : timing);
    }
    for (const presence of arrivals) animatePagePaneItemArrival(presence, timing, crossfadeEasing, animations);
};

export { isPagePaneItemMorphable, animatePagePaneItems, capturePagePaneScrollAnchor, selectPagePaneGhostItems, isPagePaneItemContainer, isPagePaneItemSurface, resolvePagePaneItemScale, restorePagePaneScrollAnchor, shouldCrossfadePagePaneItem, measurePagePaneItemOrigin, measurePagePaneItems, measurePagePaneTargetItems, resolvePagePaneSection, selectPagePaneItemsArriving, selectPagePaneItemsInView };
export type { PagePaneItemBox, PagePaneItemPositions, PagePaneScrollAnchor };
