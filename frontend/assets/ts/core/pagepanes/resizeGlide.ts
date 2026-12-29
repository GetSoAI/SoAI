/* SoAI - Glide for pane items whose layout slot jumps while a divider resizes panes [frontend/assets/ts/core/pagepanes/resizeGlide.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { glideReorderTarget } from '@core/animations/reorderMotion.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureGridColumnCount, measureLayoutBox, measurePaintedTranslate, type GeometryBox, type GeometryPoint } from '@core/layout/elementGeometry.ts';
import { PAGE_PANE_HEADER_SELECTOR } from '@core/layout/paneRelayout.ts';
import { isPagePaneItemContainer, isPagePaneItemSurface, measurePagePaneItemOrigin, measurePagePaneItems, resolvePagePaneSection } from '@core/pagepanes/motionContent.ts';
import { readPagePaneDuration, readPagePaneToken } from '@core/pagepanes/motionStage.ts';

interface PagePaneGlidePlacement {
    readonly row: number;
    readonly column: number;
    readonly alone: boolean;
}

interface PagePaneGlideSlot {
    readonly root: HTMLElement;
    readonly anchor: HTMLElement | null;
    x: number;
    y: number;
    placement: PagePaneGlidePlacement | null;
    shown: boolean;
}

interface PagePaneGlideFrame {
    readonly left: number;
    readonly top: number;
    readonly view: GeometryBox;
    readonly resized: number;
}

interface PagePaneGlideMeasurement {
    readonly item: HTMLElement;
    readonly slot: PagePaneGlideSlot;
    readonly frame: PagePaneGlideFrame;
    readonly left: number;
    readonly top: number;
    readonly height: number;
    readonly offset: { readonly x: number; readonly y: number };
    readonly appeared: boolean;
}

const PAGE_PANE_GLIDE_SETTLED_PX = 0.5;
const PAGE_PANE_GLIDE_JUMP_PX = 8;
const PAGE_PANE_GLIDE_ROW_TOLERANCE_PX = 1;
const PAGE_PANE_GLIDE_VISIT_BUDGET = 2000;
const PAGE_PANE_GLIDE_SLOT_LIMIT = 320;

interface PagePaneGlideVisit {
    readonly element: HTMLElement;
    readonly anchor: HTMLElement | null;
    readonly tile: boolean;
}

const isPagePaneGlideTileGrid = (display: string, children: readonly HTMLElement[]): boolean => {
    if (!isPagePaneItemContainer(display)) return false;
    const kinds = new Set<string>();
    return children.some((child) => {
        const kind = child.classList.item(0) ?? child.tagName;
        if (kinds.has(kind)) return true;
        kinds.add(kind);
        return false;
    });
};

const collectPagePaneGlideSurfaces = (items: Iterable<HTMLElement>, headerAncestors: ReadonlySet<Element>): Map<HTMLElement, PagePaneGlideVisit> => {
    const surfaces = new Map<HTMLElement, PagePaneGlideVisit>();
    const queue: PagePaneGlideVisit[] = Array.from(items, (element) => ({ element, anchor: null, tile: false }));
    for (let index = 0; index < queue.length && surfaces.size < PAGE_PANE_GLIDE_SLOT_LIMIT; index += 1) {
        const visit = queue[index];
        if (visit === undefined) break;
        if (visit.element.closest(PAGE_PANE_HEADER_SELECTOR)) continue;
        const style = getComputedStyleStrict(visit.element);
        const tracked = !headerAncestors.has(visit.element) && (visit.tile || isPagePaneItemSurface(style));
        if (tracked) surfaces.set(visit.element, visit);
        if (style.display === 'none') continue;
        const children = Array.from(visit.element.children).filter((child): child is HTMLElement => child instanceof HTMLElement);
        const tile = isPagePaneGlideTileGrid(style.display, children);
        for (const element of children.slice(0, Math.max(0, PAGE_PANE_GLIDE_VISIT_BUDGET - queue.length))) queue.push({ element, anchor: tracked ? visit.element : visit.anchor, tile });
    }
    return surfaces;
};

const resolvePagePaneGlidePlacements = (measurements: readonly PagePaneGlideMeasurement[]): Map<HTMLElement, PagePaneGlidePlacement> => {
    const groups = new Map<Element | null, PagePaneGlideMeasurement[]>();
    for (const measurement of measurements) {
        const group = groups.get(measurement.item.parentElement) ?? [];
        group.push(measurement);
        groups.set(measurement.item.parentElement, group);
    }
    const placements = new Map<HTMLElement, PagePaneGlidePlacement>();
    for (const group of groups.values()) {
        const rows: PagePaneGlideMeasurement[][] = [];
        let rowTop = Number.NEGATIVE_INFINITY;
        for (const measurement of [...group].sort((first, second) => first.top - second.top)) {
            if (measurement.top - rowTop > PAGE_PANE_GLIDE_ROW_TOLERANCE_PX) {
                rowTop = measurement.top;
                rows.push([]);
            }
            rows.at(-1)?.push(measurement);
        }
        rows.forEach((members, row) => {
            members.sort((first, second) => first.left - second.left);
            let column = 0;
            for (const measurement of members) {
                while ((members[column]?.left ?? measurement.left) < measurement.left - PAGE_PANE_GLIDE_ROW_TOLERANCE_PX) column += 1;
                placements.set(measurement.item, { row, column, alone: group.length === 1 });
            }
        });
    }
    return placements;
};

const isPagePaneGlideInView = (top: number, height: number, view: GeometryBox): boolean => top < view.bottom && top + height > view.top;

interface AnchoredGlideGroup {
    columns: number | null;
    controls: Map<HTMLElement, { anchor: HTMLElement; position: GeometryPoint | null }>;
}

const ANCHORED_GROUP_SELECTOR = '[data-pane-glide-group]';
const ANCHORED_CONTROL_SELECTOR = '[data-pane-glide-control]';
const REST_POSITION = { x: 0, y: 0 };

class PagePaneResizeGlide {
    readonly #groups = new Map<HTMLElement, AnchoredGlideGroup>();
    readonly #slots = new Map<HTMLElement, PagePaneGlideSlot>();
    readonly #glides = new Map<HTMLElement, Animation>();
    readonly #widths = new Map<HTMLElement, number>();
    #timing: KeyframeAnimationOptions | null = null;

    capture(container: HTMLElement, roots: readonly HTMLElement[], pointerDrag = false): void {
        this.release();
        const duration = readPagePaneDuration(container, '--motion-pane-reflow-duration');
        this.#timing = duration > 0 && typeof container.animate === 'function' && !isReducedAnimationScope(container) ? { duration, easing: readPagePaneToken(container, '--motion-pane-ease') || 'ease-out' } : null;
        if (this.#timing === null) return;
        for (const root of roots) {
            const headerAncestors = new Set<Element>();
            for (const header of dom.resolveAll(PAGE_PANE_HEADER_SELECTOR, root)) {
                for (let ancestor = header.parentElement; ancestor !== null && ancestor !== root; ancestor = ancestor.parentElement) headerAncestors.add(ancestor);
            }
            const anchored = pointerDrag ? this.#captureAnchored(root) : null;
            for (const [surface, { anchor }] of collectPagePaneGlideSurfaces(measurePagePaneItems(root).keys(), headerAncestors)) {
                if (!anchored?.has(surface)) this.#slots.set(surface, { root, anchor, x: 0, y: 0, placement: null, shown: true });
            }
        }
        this.#measure(new Map());
    }

    track(): void {
        const timing = this.#timing;
        if (timing === null) return;
        const keyframes = this.#measure(new Map());
        const shifts = this.#measureAnchored();
        for (const [item, frames] of keyframes) {
            this.#glides.get(item)?.cancel();
            this.#trackAnimation(item, item.animate(frames, timing));
        }
        for (const [item, shift] of shifts) {
            if (shift === null) this.#glides.get(item)?.cancel();
            else this.#trackAnimation(item, glideReorderTarget(item, REST_POSITION, shift));
        }
    }

    #trackAnimation(item: HTMLElement, glide: Animation | null): void {
        if (glide === null || this.#glides.get(item) === glide) return;
        this.#glides.set(item, glide);
        const settled = (): void => {
            if (this.#glides.get(item) === glide) this.#glides.delete(item);
        };
        glide.addEventListener('finish', settled, { once: true });
        glide.addEventListener('cancel', settled, { once: true });
    }

    #captureAnchored(root: HTMLElement): ReadonlySet<HTMLElement> {
        const targets = new Set<HTMLElement>();
        for (const group of dom.resolveAll(ANCHORED_GROUP_SELECTOR, root)) {
            if (!(group instanceof HTMLElement)) continue;
            const controls: AnchoredGlideGroup['controls'] = new Map();
            let groupBox: GeometryBox | null = null;
            for (const anchor of group.children) {
                if (!(anchor instanceof HTMLElement)) continue;
                const direct = anchor.matches(ANCHORED_CONTROL_SELECTOR);
                const reference = direct ? group : anchor;
                const candidates = direct ? [anchor] : dom.resolveAll(ANCHORED_CONTROL_SELECTOR, anchor);
                if (candidates.length === 0) continue;
                const box = direct ? (groupBox ??= measureLayoutBox(group)) : measureLayoutBox(reference);
                for (const control of candidates) {
                    if (!(control instanceof HTMLElement) || control.closest(ANCHORED_GROUP_SELECTOR) !== group) continue;
                    controls.set(control, { anchor: reference, position: this.#measureControl(control, box) });
                    targets.add(control);
                }
            }
            if (controls.size > 0) this.#groups.set(group, { columns: measureGridColumnCount(group), controls });
        }
        return targets;
    }

    #measureControl(control: HTMLElement, anchor: GeometryBox): GeometryPoint | null {
        const box = measureLayoutBox(control);
        if (!control.isConnected || box.width === 0 || box.height === 0) return null;
        const offset = this.#glides.has(control) ? measurePaintedTranslate(control) : REST_POSITION;
        return { x: box.left - anchor.left - offset.x, y: box.top - anchor.top - offset.y };
    }

    #measureAnchored(): Map<HTMLElement, GeometryPoint | null> {
        const shifts = new Map<HTMLElement, GeometryPoint | null>();
        const anchors = new Map<HTMLElement, GeometryBox>();
        for (const [group, state] of this.#groups) {
            const columns = measureGridColumnCount(group);
            for (const [item, slot] of state.controls) {
                const anchor = anchors.get(slot.anchor) ?? measureLayoutBox(slot.anchor);
                anchors.set(slot.anchor, anchor);
                const position = this.#measureControl(item, anchor);
                if ((columns !== state.columns && slot.anchor !== group) || position === null) shifts.set(item, null);
                else if (slot.position !== null) {
                    const shift = { x: slot.position.x - position.x, y: slot.position.y - position.y };
                    if (shift.x !== 0 || shift.y !== 0) shifts.set(item, shift);
                }
                slot.position = position;
            }
            state.columns = columns;
        }
        return shifts;
    }

    cancelAnchoredControls(): void {
        for (const { controls } of this.#groups.values()) {
            for (const item of controls.keys()) this.#glides.get(item)?.cancel();
        }
        this.#groups.clear();
    }

    release(): void {
        this.#groups.clear();
        this.#slots.clear();
        this.#widths.clear();
        this.#timing = null;
    }

    dispose(): void {
        this.release();
        for (const glide of this.#glides.values()) glide.cancel();
        this.#glides.clear();
    }

    #frame(root: HTMLElement, frames: Map<HTMLElement, PagePaneGlideFrame | null>): PagePaneGlideFrame | null {
        if (frames.has(root)) return frames.get(root) ?? null;
        const section = resolvePagePaneSection(root);
        const view = section === null ? null : measureLayoutBox(section);
        const frame = section === null || view === null ? null : { ...measurePagePaneItemOrigin(section), view, resized: Math.abs(view.width - (this.#widths.get(root) ?? view.width)) };
        if (view !== null) this.#widths.set(root, view.width);
        frames.set(root, frame);
        return frame;
    }

    #anchor(anchor: HTMLElement, anchors: Map<HTMLElement, { readonly left: number; readonly top: number }>): { readonly left: number; readonly top: number } {
        const known = anchors.get(anchor);
        if (known !== undefined) return known;
        const origin = measurePagePaneItemOrigin(anchor);
        anchors.set(anchor, origin);
        return origin;
    }

    #measure(frames: Map<HTMLElement, PagePaneGlideFrame | null>): Map<HTMLElement, PropertyIndexedKeyframes> {
        const measurements: PagePaneGlideMeasurement[] = [];
        for (const [item, slot] of this.#slots) {
            const frame = this.#frame(slot.root, frames);
            if (frame === null || !item.isConnected) {
                this.#slots.delete(item);
                continue;
            }
            const box = measureLayoutBox(item);
            const shown = box.width > 0 && box.height > 0;
            const appeared = shown && !slot.shown;
            slot.shown = shown;
            if (!shown) continue;
            const offset = this.#glides.has(item) ? measurePaintedTranslate(item) : { x: 0, y: 0 };
            measurements.push({ item, slot, frame, left: box.left - offset.x, top: box.top - offset.y, height: box.height, offset, appeared });
        }
        const placements = resolvePagePaneGlidePlacements(measurements);
        const jumps = new Map<HTMLElement, PropertyIndexedKeyframes>();
        const anchors = new Map<HTMLElement, { readonly left: number; readonly top: number }>();
        for (const { item, slot, frame, left, top, height, offset, appeared } of measurements) {
            const origin = slot.anchor === null ? frame : this.#anchor(slot.anchor, anchors);
            const horizontalPosition = left - origin.left;
            const verticalPosition = top - origin.top;
            const jump = { x: offset.x - (horizontalPosition - slot.x), y: offset.y - (verticalPosition - slot.y) };
            const placement = placements.get(item) ?? null;
            const replaced = slot.placement !== null && placement !== null && (slot.placement.row !== placement.row || slot.placement.column !== placement.column);
            const moved = replaced || Math.abs(horizontalPosition - slot.x) > frame.resized + PAGE_PANE_GLIDE_JUMP_PX || (placement?.alone === true && Math.abs(verticalPosition - slot.y) > Math.max(PAGE_PANE_GLIDE_JUMP_PX, height / 2));
            slot.placement = placement;
            slot.x = horizontalPosition;
            slot.y = verticalPosition;
            const startedInView = isPagePaneGlideInView(top + jump.y, height, frame.view);
            if (appeared || (moved && !startedInView && isPagePaneGlideInView(top, height, frame.view))) jumps.set(item, { opacity: 0, offset: 0 });
            else if (moved && startedInView && Math.hypot(jump.x, jump.y) > PAGE_PANE_GLIDE_SETTLED_PX) jumps.set(item, { translate: [`${String(jump.x)}px ${String(jump.y)}px`, '0px 0px'] });
        }
        return jumps;
    }
}

export { PagePaneResizeGlide };
